"""工作台：每个项目一个单文件页面 <项目>/workbench.html，所有工序的页面在同一页里切 tab。

    vk pages workbench [项目]        # 其他 vk pages / vk preview 跑完会自动刷新它

七步：素材、文案、风格、分镜（含可选试映）、动效（含配音）、封面、渲染。
文案、风格、分镜、动效四个 tab 直接渲染在页里；概览、试映是只读报告，用 iframe srcdoc 嵌进来（仍是同一个文件、离线可开）；
动效用 iframe 嵌同目录的 preview.html（体积大，不内联；点右边的句子会带 #t=秒 重载预览跳到那一句）。
所有 tab 的改动（改稿、选风格、分镜意见、动效备注）汇总到右上角「复制意见」：一段带 JSON 的文字，
`vk pages script --apply` 能直接吃（vk=script-desk 的 lines；风格选择等是额外字段，apply 会忽略）。
改动存在浏览器本地（localStorage，按项目和稿子内容区分）。只做桌面端。
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

E = html.escape

CSS = """
:root{--bg:#F4F2EE;--card:#fff;--ink:#1F2329;--mute:#6B7280;--line:#E3E0DA;--acc:#C2410C;--doc:#2B5BD7;--soft:#F7F6F3}
*{box-sizing:border-box}html,body{margin:0}
body{background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC","Helvetica Neue",sans-serif}
header{position:sticky;top:0;z-index:10;background:rgba(244,242,238,.96);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.hd{max-width:1360px;margin:0 auto;padding:0 24px;display:flex;align-items:center;gap:22px;height:60px}
h1{font-size:17px;margin:0;white-space:nowrap}
.tabs{display:flex;gap:4px;height:100%}
.tab{border:none;background:none;border-radius:0;font:inherit;font-size:16px;font-weight:600;color:var(--mute);padding:0 16px;cursor:pointer;border-bottom:3px solid transparent;height:100%;white-space:nowrap}
.tab.on{color:var(--ink);border-bottom-color:var(--acc)}.tab.off{color:#B8B4AC;font-weight:500}
.tab b[hidden]{display:none}
.tab b{display:inline-block;min-width:20px;font-size:12px;color:#fff;background:var(--acc);border-radius:999px;padding:0 6px;margin-left:6px;vertical-align:2px;font-weight:600}
.sum{flex:1;color:var(--mute);font-size:13px;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sum b{color:var(--ink)}
.st{font-size:13px;color:var(--mute);max-width:300px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.st.ok{color:#15803d}.st.err{color:#B91C1C}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:5px 12px}
button.pri{background:var(--ink);color:#fff;border-color:var(--ink)}
main{max-width:1360px;margin:0 auto;padding:28px 24px 80px}
.pane{display:none}.pane.on{display:block}
.tip{color:var(--mute);font-size:13px;margin:0 0 14px}
.miss{max-width:680px;margin:60px auto;padding:22px 28px;background:var(--card);border-left:5px solid #CFCBC3;border-radius:6px}
.miss code{background:var(--soft);padding:2px 6px;word-break:break-all}
.chip{display:inline-block;font-size:12px;font-weight:700;border-radius:999px;padding:1px 10px;color:#fff;background:var(--acc)}
.num{font-size:20px;font-weight:700;color:var(--mute);text-align:center}
textarea,input[type=text],select{font:inherit;width:100%;border:1px solid var(--line);border-radius:8px;padding:7px 10px;background:#FCFBF9;color:var(--ink)}
select{width:auto;font-size:13px;padding:2px 6px}
textarea{resize:vertical}textarea:focus,input:focus{outline:2px solid #94A3B8;background:#fff}
.dash{border-style:dashed}
.meter{display:flex;align-items:center;gap:14px;margin-bottom:14px}
.bar{flex:1;height:10px;border-radius:5px;background:#E6E2DB;overflow:hidden;display:flex}.bar i{display:block;height:100%;border-right:1px solid #fff}
.tx{display:grid;grid-template-columns:36px 210px 1fr 200px;gap:14px;background:var(--card);border:1px solid var(--line);border-left:5px solid var(--acc);border-radius:10px;padding:12px 14px;margin-bottom:8px}
.tx textarea.t{font-size:19px;font-weight:500;line-height:1.5;min-height:46px}
.tx .fr img,.tx .fr .ph{width:210px;aspect-ratio:3/4;object-fit:cover;border-radius:6px;border:1px solid var(--line);display:block;cursor:zoom-in}
.tx .fr .ph{background:#ECE8E1;color:var(--mute);font-size:12px;display:flex;align-items:center;justify-content:center;cursor:default;text-align:center;padding:8px}
.tx .side{font-size:13px;color:var(--mute);display:flex;flex-direction:column;gap:6px;align-items:flex-start}
.tx .side button{font-size:12px;padding:1px 8px}
.chg{color:#B45309;font-weight:700}.was{font-size:13px;color:var(--mute);margin-top:4px}
.two{display:grid;grid-template-columns:1.3fr 1fr;gap:8px;margin-top:8px}
.two label{font-size:12px;color:var(--mute);display:block}
.sb{display:grid;grid-template-columns:36px auto 1fr;gap:18px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:10px}
.sb.skip{background:transparent;border-style:dashed;padding:8px 14px;grid-template-columns:36px 1fr}
.shots{display:flex;gap:10px}.shot{position:relative;width:210px}
.shot img,.shot .ph{width:210px;aspect-ratio:3/4;object-fit:cover;border-radius:6px;border:1px solid var(--line);display:block;cursor:zoom-in}
.shot .ph{background:#ECE8E1;color:var(--mute);font-size:12px;display:flex;align-items:center;justify-content:center;cursor:default}
.shot .lb{position:absolute;left:6px;top:6px;background:rgba(17,19,22,.75);color:#fff;font-size:11px;padding:0 7px;border-radius:5px}
.shot button{margin-top:6px;width:100%;font-size:12px;padding:3px 0}
.shot.sel img{outline:3px solid var(--acc)}.shot.sel button{background:var(--acc);color:#fff;border-color:var(--acc)}
.vo{font-size:20px;font-weight:600;line-height:1.5;margin:6px 0 10px}
.mv{width:100%;font-size:14.5px;line-height:1.75;color:#373C43;background:var(--soft)}
.meta{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px;color:var(--mute)}
.pick{display:flex;gap:10px;align-items:center;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px}
.pick button.on{background:var(--ink);color:#fff;border-color:var(--ink)}.pick small{color:var(--mute)}
.mvw{display:grid;grid-template-columns:auto 1fr;gap:22px;align-items:start}
.pv{height:calc(100vh - 120px);max-height:1000px;aspect-ratio:3/4;border:0;border-radius:12px;background:#000;display:block}
.lines{background:var(--card);border-radius:10px;border:1px solid var(--line);max-height:calc(100vh - 330px);overflow:auto;padding:6px}
.ln{padding:6px 10px;border-radius:8px;cursor:pointer;font-size:14.5px;display:flex;gap:10px}
.ln span{color:var(--mute);font-variant-numeric:tabular-nums;font-size:12px;width:44px;flex:none;padding-top:2px}
.ln:hover{background:#0000000a}.ln.now{background:#C2410C14;color:var(--acc);font-weight:700}
.mnote{margin-top:12px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.mnote .row{display:flex;gap:8px}.mnote .row button{white-space:nowrap}.mnote .row input.tm{width:84px;flex:none}
.mnote ul{list-style:none;margin:10px 0 0;padding:0}
.mnote li{display:flex;gap:10px;align-items:flex-start;padding:6px 0;border-top:1px solid var(--line);font-size:14px}
.mnote li a{color:var(--acc);font-variant-numeric:tabular-nums;cursor:pointer;flex:none;font-weight:700}
.mnote li .x{margin-left:auto;border:none;background:none;color:var(--mute);padding:0 4px}
iframe.doc{width:100%;border:0;background:#F6F4EF;border-radius:10px;min-height:500px;display:block}
.lbx{position:fixed;inset:0;background:rgba(0,0,0,.85);display:none;align-items:center;justify-content:center;z-index:30;cursor:zoom-out}
.lbx img{max-width:94vw;max-height:94vh}
.toast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:var(--ink);color:#fff;padding:10px 18px;border-radius:10px;opacity:0;transition:opacity .2s;pointer-events:none;z-index:40}
.toast.on{opacity:1}
.vtop{display:flex;gap:16px;align-items:center;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px}
.vtop audio{height:34px;width:420px}.vtop label{font-size:13px;color:var(--mute);display:flex;gap:8px;align-items:center}
.vr{display:grid;grid-template-columns:36px 1fr 560px;gap:14px;align-items:center;background:var(--card);border:1px solid var(--line);border-left:5px solid #CFCBC3;border-radius:10px;padding:10px 14px;margin-bottom:6px}
.vr.on{border-left-color:var(--acc);background:#FFF8F3}.vr.adj{border-left-color:#B45309}
.vr .vt{font-size:16px;line-height:1.5}.vr .vt small{display:block;color:var(--mute);font-size:12px;font-variant-numeric:tabular-nums}
.vr input.vn{margin-top:6px;font-size:13px;padding:4px 8px}
.vc{display:grid;grid-template-columns:44px 1fr 1fr;gap:6px 14px;align-items:center;font-size:13px;color:var(--mute)}
.vc label{display:flex;gap:6px;align-items:center;white-space:nowrap}.vc input[type=range]{width:110px}.vc b{color:var(--ink);font-variant-numeric:tabular-nums;min-width:38px;display:inline-block}
.vc .pl{grid-row:span 2;width:40px;height:40px;border-radius:50%;padding:0;font-size:15px}
.vc select{font-size:13px}
"""

EXTRA_CSS = """
.hd{gap:12px;max-width:1550px}.hd select,details{border:1px solid var(--line);border-radius:8px;background:white;color:inherit;font:inherit;padding:8px}
.hd select{font-size:13px;max-width:170px}.tab{padding:0 9px;white-space:nowrap;font-size:14px}.hd h1{max-width:240px;min-width:0;overflow:hidden;text-overflow:ellipsis}
details{padding:14px;margin:12px 0}summary{cursor:pointer;font-weight:600}details[open] summary{margin-bottom:14px}
@media(max-width:1250px){.hd{padding:0 12px;gap:7px}.sum{display:none}.tab{padding:0 6px}.hd h1{max-width:120px}}
"""

BODY = """
<header><div class="hd">
  <h1 id="ttl"></h1>
  <nav class="tabs" id="tabs"></nav>
  <div class="sum" id="sum"></div>
  <span class="st" id="st"></span><button id="rf" hidden>刷新看看</button>
  <select id="target" aria-label="收件助手"><option value="gpt-6.3-astra">GPT-6.3 Astra · Codex</option><option value="claude">Claude Code</option></select>
  <button id="copy" class="pri">复制意见</button>
</div></header>
<main>
  <section class="pane" id="p-overview"></section>
  <section class="pane" id="p-text">
    <p class="tip">一句一行。直接在框里改口播、写「这一屏大致画什么」和给助手 的备注；改过的句子标「改过」，可以「用回原稿」。时长按配音实测语速估，配音后以真实时长为准。</p>
    <div class="meter"><b id="tot"></b><div class="bar" id="bar"></div><span id="cnt" style="font-size:13px;color:var(--mute)"></span></div>
    <div id="l-text"></div><button id="add" style="margin-top:6px">+ 在最后加一句</button>
  </section>
  <section class="pane" id="p-styles"><div id="l-styles"></div></section>
  <section class="pane" id="p-sb"><div id="l-sb"></div>
    <details id="panel-more" hidden><summary>查看观众试映</summary><div id="p-panel"></div></details></section>
  <section class="pane" id="p-mv"><details id="voice-more"><summary>配音与停顿</summary><div id="l-voice"></div></details>
    <div id="l-mv"></div></section>
  <section class="pane" id="p-cover"></section>
  <section class="pane" id="p-final"></section>
</main>
<div class="lbx" id="lbx"><img id="lbi" alt=""></div><div class="toast" id="toast"></div>
"""

JS = r"""
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt = t => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;
const chars = s => [...(s||"")].filter(c => c >= "一" && c <= "鿿").length + ((s||"").match(/[A-Za-z]+|\d+(?:\.\d+)?/g) || []).length;
const est = s => { s = (s||"").trim(); if (!s) return 0; const p = (s.replace(/[。？！?!]+$/, "").match(/[，,、：:；;。？！?!]/g) || []).length; return chars(s) / D.cps + D.edge + D.comma * p; };
const init = () => D.rows.map(r => ({...r}));
let S = {rows: init(), pickAll: "", picks: {}, snote: {}, mv: [], va: {}, tab: ""};
try { const x = JSON.parse(localStorage.getItem(D.key)); if (x && x.rows) S = Object.assign(S, x); } catch (e) {}
const save = () => { try { localStorage.setItem(D.key, JSON.stringify(S)); } catch (e) {} badges(); };
const orig = r => r.from ? D.rows.find(x => x.from === r.from) : null;
const changed = r => { const o = orig(r); return !o || o.text !== r.text || o.shot !== r.shot || o.scene !== r.scene || (r.note||"") !== (o.note||""); };
const rowOf = n => S.rows.find(r => r.from === n);
const pal = ["#C2410C", "#2B5BD7", "#15803d", "#8e44ad", "#b45309", "#0e7490"];
const scol = id => pal[Math.max(0, D.scenes.findIndex(s => s.id === id)) % pal.length];
const miss = (name, cmd) => `<div class="miss"><b>${name}：还没到这一步</b><p>命令是 <code>${esc(cmd)}</code></p></div>`;

/* ---------- tabs ---------- */
$("#target").value = S.target === "claude" ? "claude" : "gpt-6.3-astra";
$("#target").onchange = () => {S.target=$("#target").value; save();};
const lazy = {};
$("#panel-more").hidden = !D.docs.panel;
$("#panel-more").ontoggle = () => { if ($("#panel-more").open) showDoc("panel"); };
$("#voice-more").ontoggle = () => { if ($("#voice-more").open) renderVoice(); };
function tab(name) {
  S.tab = name; save();
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("on", b.dataset.k === name));
  document.querySelectorAll(".pane").forEach(p => p.classList.toggle("on", p.id === "p-" + name));
  if (name === "sb") renderSB();
  if (name === "styles") renderStyles();
  if (name === "mv") renderMV();
  if (name !== "mv") vStop();
  showDoc(name);
}
function showDoc(name) {
  if (!lazy[name] && D.docs[name] != null) { lazy[name] = 1; const f = document.createElement("iframe"); f.className = "doc"; f.srcdoc = D.docs[name];
    f.onload = () => { try { f.style.height = f.contentDocument.documentElement.scrollHeight + 24 + "px"; } catch (e) {} };
    $("#p-" + name).appendChild(f); }
  if (D.docs[name] == null && ["overview", "cover", "final"].includes(name) && !lazy[name]) { lazy[name] = 1; $("#p-" + name).innerHTML = miss(D.tabs.find(t => t.k === name).n, D.tabs.find(t => t.k === name).c); }
}
$("#tabs").innerHTML = D.tabs.map(t => `<button class="tab${t.ok ? "" : " off"}" data-k="${t.k}">${esc(t.n)}<b id="n-${t.k}" hidden></b></button>`).join("");
$("#tabs").onclick = e => { const b = e.target.closest(".tab"); if (b) tab(b.dataset.k); };
$("#ttl").textContent = D.title;
$("#ttl").title = D.title;

/* ---------- 文案 ---------- */
function meter() {
  const tot = S.rows.reduce((a, r) => a + est(r.text) + D.pause, 0) + D.tail;
  $("#tot").textContent = "预计 " + tot.toFixed(0) + " 秒"; $("#tot").style.color = D.limit && tot > D.limit ? "#B91C1C" : "";
  const W = Math.max(tot, D.limit || 0);
  $("#bar").innerHTML = S.rows.map(r => `<i style="width:${(est(r.text) + D.pause) / W * 100}%;background:${scol(r.scene)}"></i>`).join("");
  $("#cnt").textContent = `${S.rows.length} 句 · 改过 ${S.rows.filter(changed).length} 句${D.limit ? " · 上限 " + D.limit + " 秒" : ""}`;
  document.querySelectorAll("#l-text .tx").forEach((el, i) => {
    const r = S.rows[i]; if (!r) return; el.querySelector(".es").textContent = est(r.text).toFixed(1);
    el.style.borderLeftColor = scol(r.scene);
    const t = el.querySelector(".st"); t.className = "st" + (changed(r) ? " chg" : ""); t.textContent = !r.from ? "新加的" : changed(r) ? "改过" : "原稿";
  });
  $("#sum").innerHTML = `<b>预计 ${tot.toFixed(0)} 秒</b> · ${S.rows.length} 句 · 改过 ${S.rows.filter(changed).length} 句`;
}
function renderText() {
  $("#l-text").innerHTML = S.rows.map((r, i) => {
    const o = orig(r), opts = D.scenes.map(s => `<option value="${esc(s.id)}"${s.id === r.scene ? " selected" : ""}>${esc(s.name)}</option>`).join("");
    const im = r.from && D.frames[r.from];
    return `<div class="tx" data-i="${i}"><div class="num">${i + 1}</div>
      <div class="fr">${im ? `<img src="${im}" alt="第 ${r.from} 句画面">` : `<div class="ph">${r.from ? "这句还没截图<br>vk pages storyboard --all" : "新加的句子<br>还没有画面"}</div>`}</div>
      <div><textarea class="t" rows="2" data-k="text">${esc(r.text)}</textarea>
        ${o && o.text !== r.text ? `<div class="was">原稿：<s>${esc(o.text)}</s></div>` : ""}
        <div class="two"><div><label>这一屏大致画什么（助手照它做画面）</label><textarea class="dash" rows="2" data-k="shot">${esc(r.shot)}</textarea></div>
          <div><label>备注给助手（补资料、补数据、哪里要改；不上屏）</label><textarea class="dash" rows="2" data-k="note">${esc(r.note)}</textarea></div></div></div>
      <div class="side"><select data-k="scene">${opts}</select><div><span class="st"></span> · 约 <b class="es"></b> 秒</div>
        <div>${o ? '<button data-a="back">用回原稿</button> ' : ""}<button data-a="ins">下面加一句</button> <button data-a="del">删掉</button></div></div></div>`;
  }).join(""); meter(); badges();
}
$("#l-text").addEventListener("input", e => { const k = e.target.dataset.k; if (!k || k === "scene") return; S.rows[+e.target.closest(".tx").dataset.i][k] = e.target.value; save(); meter(); });
$("#l-text").addEventListener("change", e => { if (e.target.dataset.k === "scene") { S.rows[+e.target.closest(".tx").dataset.i].scene = e.target.value; save(); meter(); } });
$("#l-text").addEventListener("click", e => {
  if (e.target.tagName === "IMG") return lb(e.target.src);
  const a = e.target.dataset.a; if (!a) return; const i = +e.target.closest(".tx").dataset.i, r = S.rows[i];
  if (a === "back") S.rows[i] = {...orig(r)};
  if (a === "ins") S.rows.splice(i + 1, 0, {from: null, scene: r.scene, text: "", shot: "", note: ""});
  if (a === "del" && confirm(`删掉第 ${i + 1} 句？`)) S.rows.splice(i, 1);
  save(); renderText();
});
$("#add").onclick = () => { S.rows.push({from: null, scene: S.rows.length ? S.rows[S.rows.length - 1].scene : (D.scenes[0] || {}).id, text: "", shot: "", note: ""}); save(); renderText(); };

/* ---------- 风格 / 分镜 ---------- */
const lb = src => { $("#lbi").src = src; $("#lbx").style.display = "flex"; };
$("#lbx").onclick = () => $("#lbx").style.display = "none";
function renderStyles() {
  const st = D.styles;
  if (!st) { $("#l-styles").innerHTML = miss("风格（三选一）", D.tabs.find(t => t.k === "styles").c); return; }
  const vs = st.variants;
  let h = `<p class="tip">三版表达风格，每版只做开头几句（开头最决定观众留不留，风格在开头就看得出）。一行是同一句的三版画面：点「选这张」逐句选，或者在上面直接整体选一版；也可以混搭，比如「B 的开头 + C 的配色」写在下面的框里。</p>
    <div class="pick"><b>整体选：</b>${vs.map(v => `<button data-all="${v.v}" class="${S.pickAll === v.v ? "on" : ""}">${v.v} ${esc(v.name)}</button>`).join("")}<button data-all="">清除</button>
    <small>${vs.map(v => v.v + "：" + esc(v.desc)).join(" ；")}</small></div>`;
  h += st.rows.map(n => { const r = rowOf(n); if (!r) return "";
    return `<div class="sb" style="grid-template-columns:36px auto 1fr"><div class="num">${r.from}</div>
      <div class="shots">${vs.map(v => { const im = st.imgs[v.v][n], on = S.picks[n] === v.v;
        return `<div class="shot${on ? " sel" : ""}">${im ? `<img src="${im}">` : '<div class="ph">没截到</div>'}<span class="lb">${v.v} · ${esc(v.name)}</span><button data-n="${n}" data-v="${v.v}">${on ? "已选这张" : "选这张"}</button></div>`; }).join("")}</div>
      <div><div class="meta"><span class="chip" style="background:${scol(r.scene)}">${esc((D.scenes.find(s => s.id === r.scene) || {}).name || r.scene)}</span><span>第 ${r.from} 句</span></div><div class="vo">${esc(r.text)}</div></div></div>`; }).join("");
  h += `<textarea class="dash" id="mixnote" rows="2" placeholder="混搭或补充说明，如：B 的开头 + C 的配色；可留空">${esc(S.mix || "")}</textarea>`;
  $("#l-styles").innerHTML = h;
}
$("#l-styles").addEventListener("click", e => {
  const b = e.target.closest("button"), im = e.target.closest("img");
  if (im) return lb(im.src);
  if (!b) return;
  if (b.dataset.all !== undefined) { S.pickAll = b.dataset.all; save(); renderStyles(); }
  else if (b.dataset.n) { const n = b.dataset.n; if (S.picks[n] === b.dataset.v) delete S.picks[n]; else S.picks[n] = b.dataset.v; save(); renderStyles(); }
});
$("#l-styles").addEventListener("input", e => { if (e.target.id === "mixnote") { S.mix = e.target.value; save(); } });
function renderSB() {
  if (!D.hasFrames) { $("#l-sb").innerHTML = miss("分镜", D.tabs.find(t => t.k === "sb").c); return; }
  $("#l-sb").innerHTML = `<p class="tip">每句的关键画面（真实 composition 里截的静帧，点图放大）。没截图的句子只列文字，整片动效会照同一种风格做。「这一屏怎么动」改的是文案 tab 里同一个字段；下面的框写你对这一屏的意见。</p>` + S.rows.map((r, i) => {
    const im = r.from && D.frames[r.from], sc = D.scenes.find(s => s.id === r.scene) || {};
    if (!im) return `<div class="sb skip" data-i="${i}"><div class="num">${i + 1}</div><div><span class="meta">${esc(sc.name || r.scene)} · 没截图</span> ${esc(r.text)}</div></div>`;
    return `<div class="sb" data-i="${i}"><div class="num">${i + 1}</div><div class="shots"><div class="shot"><img src="${im}"><span class="lb">第 ${r.from} 句</span></div></div>
      <div><div class="meta"><span class="chip" style="background:${scol(r.scene)}">${esc(sc.name || r.scene)}</span>${changed(r) ? '<span class="chg">文案已改</span>' : ""}</div>
      <div class="vo">${esc(r.text)}</div>
      <textarea class="mv" rows="2" data-k="shot" placeholder="这一屏怎么动">${esc(r.shot)}</textarea>
      <textarea class="dash" rows="2" data-k="snote" style="margin-top:10px" placeholder="你对这一屏的意见？可留空">${esc(S.snote[r.from] || "")}</textarea></div></div>`; }).join("");
}
$("#l-sb").addEventListener("input", e => { const k = e.target.dataset.k; if (!k) return; const i = +e.target.closest(".sb").dataset.i, r = S.rows[i];
  if (k === "snote") S.snote[r.from] = e.target.value; else r[k] = e.target.value; save(); });
$("#l-sb").addEventListener("click", e => { if (e.target.tagName === "IMG") lb(e.target.src); });

/* ---------- 动效 ---------- */
let mvT = 0;
// 预览已加载就原地跳（postMessage），不重载整页；只有「重建预览」才重新加载
const jump = (f, t) => { try { f.contentWindow.postMessage({vkSeek: t}, "*"); } catch (e) { f.src = D.preview + "?r=" + Date.now() + "#t=" + t; } };
function renderMV() {
  if (!D.hasPreview) { $("#l-mv").innerHTML = miss("动效预览", D.tabs.find(t => t.k === "mv").c); return; }
  if ($("#pvf")) return renderNotes();
  $("#l-mv").innerHTML = `<div class="mvw"><iframe class="pv" id="pvf" allow="autoplay *; fullscreen *" src="${D.preview}"></iframe>
    <div><p class="tip">左边是整片动效预览（无声，点一下预览获得焦点后：空格播放、← → 快进退 5 秒）。点下面的句子会重载预览并跳到那一句。看到哪不对就在下面记一条。</p>
      <div class="lines" id="ln">${D.rows.map((r, i) => `<div class="ln" data-t="${r.t}" data-i="${i}"><span>${fmt(r.t)}</span><div>${esc(r.text)}</div></div>`).join("")}</div>
      <div class="mnote"><div class="row"><input type="text" class="tm" id="mvt" value="0:00.0" title="时刻"><input type="text" id="mvin" placeholder="看到哪不对，在这写，回车记下"><button id="mvadd">记下</button></div><ul id="mvlist"></ul></div>${live ? '<p class="tip" style="margin-top:10px">助手 改完画面后：<button id="rb">重建预览</button> <span id="rbs"></span></p>' : ""}</div></div>`;
  const f = $("#pvf"); f.onload = () => { try { f.contentWindow.focus(); } catch (e) {} };
  $("#ln").onclick = e => { const l = e.target.closest(".ln"); if (!l) return; mvT = +l.dataset.t; $("#mvt").value = fmt(mvT);
    document.querySelectorAll(".ln").forEach(x => x.classList.toggle("now", x === l)); jump(f, mvT); };
  const add = () => { const s = $("#mvin").value.trim(); if (!s) return; const m = $("#mvt").value.match(/(\d+):(\d+(?:\.\d+)?)/); S.mv.push({t: m ? +m[1] * 60 + +m[2] : mvT, txt: s}); $("#mvin").value = ""; save(); renderNotes(); };
  if ($("#rb")) $("#rb").onclick = async () => { $("#rbs").textContent = "重建中…"; try { const r = await (await fetch("/api/rebuild", {method: "POST"})).json(); $("#rbs").textContent = r.ok ? "好了，刷新页面看新版" : "失败：" + r.tail; if (r.ok) setTimeout(() => location.reload(), 600); } catch (e) { $("#rbs").textContent = "失败"; } };
  $("#mvadd").onclick = add; $("#mvin").addEventListener("keydown", e => { if (e.key === "Enter") add(); });
  $("#mvlist").onclick = e => { if (e.target.dataset.j) { S.mv.splice(+e.target.dataset.j, 1); save(); renderNotes(); } if (e.target.dataset.t) { mvT = +e.target.dataset.t; jump(f, mvT); } };
  renderNotes();
}
function renderNotes() { S.mv.sort((a, b) => a.t - b.t); const u = $("#mvlist"); if (u) u.innerHTML = S.mv.map((n, j) => `<li><a data-t="${n.t}">${fmt(n.t)}</a><span>${esc(n.txt)}</span><button class="x" data-j="${j}">✕</button></li>`).join(""); }

/* ---------- 配音 ---------- */
// 每句：试听、语速（本机变速，不花钱，浏览器里直接听得到）、音调和情绪（要重配才听得到）、和下一句的间隔、意见。
const EMO = [["", "默认"], ["calm", "平静"], ["happy", "开心"], ["surprised", "惊讶"], ["sad", "低沉"]];
const vdef = r => ({tempo: (r.v.tempo || 1), pitch: (r.v.pitch || 0), emotion: (r.v.emotion || ""), pause: (r.v.pause != null ? r.v.pause : r.gap), note: (r.v.note || "")});
const vget = r => Object.assign(vdef(r), S.va[r.n] || {});
const vchanged = r => { const a = vget(r), b = vdef(r); return ["tempo", "pitch", "emotion", "pause", "note"].some(k => String(a[k]) !== String(b[k])); };
// 配音文件里已经做过 timing.json 记的倍速（r.v.tempo），试听时只补差值，免得加速两次
const rate = r => +vget(r).tempo / (+(r.v.tempo || 1));
const au = new Audio(); au.preservesPitch = true; let vPlay = -1, vChain = false, vTimer = null;
function vStop() { au.pause(); clearTimeout(vTimer); vPlay = -1; vChain = false; vMark(); }
function vMark() { document.querySelectorAll(".vr").forEach(el => { el.classList.toggle("on", +el.dataset.i === vPlay); const b = el.querySelector(".pl"); if (b) b.textContent = +el.dataset.i === vPlay ? "■" : "▶"; }); const c = $("#vchain"); if (c) c.textContent = vChain ? "■ 停" : "▶ 从头连播"; }
function vPlayAt(i, chain) {
  const r = D.voice[i]; if (!r) return vStop();
  if (!r.src) return chain ? vPlayAt(i + 1, chain) : vStop();
  vPlay = i; vChain = chain; vMark();
  au.src = r.src + "?v=" + D.key; au.playbackRate = rate(r); au.preservesPitch = true;
  au.onended = () => { if (!vChain) return vStop(); const g = vget(r).pause; vTimer = setTimeout(() => vPlayAt(i + 1, true), Math.max(0, (g == null ? 0.6 : +g)) * 1000); };
  au.play().catch(() => vStop());
}
function renderVoice() {
  if (!D.voice || !D.voice.some(r => r.src)) { $("#l-voice").innerHTML = miss("配音", "动效定稿后按需运行 vk voice，刷新工作台"); return; }
  const emo = v => EMO.map(([k, n]) => `<option value="${k}"${v === k ? " selected" : ""}>${n}</option>`).join("");
  $("#l-voice").innerHTML = `<p class="tip">只听声音。试听的是加过人声后期（提亮、压缩）的版本，和成片里一样。默认值就是配音 skill 现在的配法：<b>1.00× = skill 定的语速</b>（不是 MiniMax 直出），停顿是 skill 排的（句间约 0.6 秒、换章节约 1 秒）；拖动是在这个基础上快一点或慢一点。点哪句的 ▶ 就从哪句开始，按下面设的间隔一直往下播（顶上的开关关掉就只播一句）。<b>语速</b>和<b>间隔</b>拖完马上就能听到（重做时在本机处理，不花钱）；<b>音调</b>和<b>情绪</b>要重配才听得到，每句约 $0.003。哪句听着别扭也可以直接写在句子下面。调好点右上角「发给助手」。</p>
    <div class="vtop"><button id="vchain" class="pri">▶ 从头连播</button>
      <label><input type="checkbox" id="vauto" ${S.vauto === false ? "" : "checked"}> 点 ▶ 后接着往下播（听句间停顿）</label>
      <label>整体语速 <input type="range" id="vall" min="0.8" max="1.3" step="0.02" value="1"><b id="valln">1.00×</b></label>
      <button id="vreset">全部回到 skill 默认</button>
      ${D.film ? `<label>成片（带配乐）<audio controls preload="none" src="${esc(D.film)}"></audio></label>` : ""}</div>` +
    D.voice.map((r, i) => { const v = vget(r), row = D.rows[i] || {};
      return `<div class="vr${vchanged(r) ? " adj" : ""}" data-i="${i}"><div class="num">${r.n}</div>
        <div class="vt">${esc(row.text || "")}<small>${fmt(r.t)} – ${fmt(r.end)}${r.src ? "" : " · 还没配音"}</small>
          <input type="text" class="vn" data-k="note" placeholder="这句哪里别扭？（可留空）" value="${esc(v.note)}"></div>
        <div class="vc"><button class="pl" ${r.src ? "" : "disabled"}>▶</button>
          <label>语速 <input type="range" data-k="tempo" min="0.8" max="1.3" step="0.02" value="${v.tempo}"><b>${(+v.tempo).toFixed(2)}×</b></label>
          <label>音调 <select data-k="pitch">${[-3,-2,-1,0,1,2,3].map(x => `<option value="${x}"${+v.pitch === x ? " selected" : ""}>${x > 0 ? "+" + x : x}</option>`).join("")}</select>
            情绪 <select data-k="emotion">${emo(v.emotion)}</select></label>
          <label>${r.gap == null ? "片尾" : "到下一句停"} ${r.gap == null ? "" : `<input type="range" data-k="pause" min="0" max="2" step="0.05" value="${v.pause}"><b>${(+v.pause).toFixed(2)}s</b>`}</label>
          <label><button data-a="vback" style="font-size:12px;padding:1px 8px">回到默认</button></label></div></div>`; }).join("");
}
function vSet(i, k, val) { const r = D.voice[i]; const cur = S.va[r.n] || {}; cur[k] = val; S.va[r.n] = cur; if (!vchanged(r)) delete S.va[r.n]; save(); }
$("#l-voice").addEventListener("input", e => {
  if (e.target.id === "vauto") { S.vauto = e.target.checked; save(); return; }
  if (e.target.id === "vall") { const x = +e.target.value; $("#valln").textContent = x.toFixed(2) + "×"; D.voice.forEach((r, i) => vSet(i, "tempo", x));
    document.querySelectorAll('.vr input[data-k="tempo"]').forEach(el => { el.value = x; el.nextElementSibling.textContent = x.toFixed(2) + "×"; }); if (vPlay >= 0) au.playbackRate = rate(D.voice[vPlay]); return; }
  const k = e.target.dataset.k, el = e.target.closest(".vr"); if (!k || !el || e.target.tagName === "SELECT") return; const i = +el.dataset.i;
  let val = e.target.value; if (k === "tempo" || k === "pause" || k === "pitch") val = +val;
  vSet(i, k, val);
  if (k === "tempo") { e.target.nextElementSibling.textContent = val.toFixed(2) + "×"; if (vPlay === i) au.playbackRate = rate(D.voice[i]); }
  if (k === "pause") e.target.nextElementSibling.textContent = val.toFixed(2) + "s";
  el.classList.toggle("adj", vchanged(D.voice[i]));
});
$("#l-voice").addEventListener("change", e => { const k = e.target.dataset.k, el = e.target.closest(".vr"); if (!k || !el || e.target.tagName !== "SELECT") return; const i = +el.dataset.i; vSet(i, k, k === "pitch" ? +e.target.value : e.target.value); el.classList.toggle("adj", vchanged(D.voice[i])); });
$("#l-voice").addEventListener("click", e => {
  if (e.target.id === "vchain") { if (vChain) vStop(); else vPlayAt(0, true); return; }
  if (e.target.id === "vreset") { if (confirm("所有句子都回到 skill 默认的配法（语速 1.00×、skill 排的停顿、音调 0、情绪默认）？")) { S.va = {}; save(); vStop(); renderVoice(); } return; }
  const el = e.target.closest(".vr"); if (!el) return; const i = +el.dataset.i;
  if (e.target.classList.contains("pl")) { if (vPlay === i) vStop(); else vPlayAt(i, S.vauto !== false); }
  if (e.target.dataset.a === "vback") { delete S.va[D.voice[i].n]; save(); renderVoice(); }
});

/* ---------- 汇总 ---------- */
function badges() {
  const nt = S.rows.filter(changed).length, np = Object.keys(S.picks).length + (S.pickAll ? 1 : 0), ns = Object.values(S.snote).filter(x => (x||"").trim()).length;
  const set = (k, n) => { const b = $("#n-" + k); if (b) { b.hidden = !n; b.textContent = n; } };
  set("text", nt); set("styles", np); set("sb", ns); set("mv", S.mv.length + (D.voice || []).filter(vchanged).length);
  set("voice", (D.voice || []).filter(vchanged).length);
  if (D.styles && !np) { const b = $("#n-styles"); b.hidden = false; b.textContent = "待选"; }
}
function outJ() {
  const lines = S.rows.filter(r => r.text.trim()).map(r => ({from: r.from, scene: r.scene, text: r.text.trim(), shot: (r.shot || "").trim(), note: (r.note || "").trim()}));
  const j = {vk: "script-desk", target: $("#target").value, stage: S.tab, project: D.project, lines};
  if (D.styles) j.style_pick = {overall: S.pickAll, per_line: S.picks, mix: (S.mix || "").trim()};
  const sn = Object.fromEntries(Object.entries(S.snote).filter(([, v]) => (v || "").trim()).map(([k, v]) => [k, v.trim()]));
  if (Object.keys(sn).length) j.storyboard_notes = sn;
  if (S.mv.length) j.motion_notes = S.mv.map(n => ({t: +n.t.toFixed(1), text: n.txt}));
  const va = (D.voice || []).filter(vchanged);
  if (va.length) j.voice_adjust = Object.fromEntries(va.map(r => { const v = vget(r); return [r.n, {tempo: +v.tempo, pitch: +v.pitch, emotion: v.emotion, pause: r.gap == null ? null : +(+v.pause).toFixed(2), note: (v.note || "").trim()}]; }));
  return j;
}
function out() {
  const j = outJ(), lines = j.lines, sn = j.storyboard_notes || {};
  const parts = [`${lines.length} 句，改过 ${S.rows.filter(changed).length} 句`];
  if (D.styles) parts.push(S.pickAll ? "整体选 " + S.pickAll : Object.keys(S.picks).length ? "逐句选了风格" : "风格还没选");
  if (Object.keys(sn).length) parts.push(`分镜意见 ${Object.keys(sn).length} 条`);
  if (S.mv.length) parts.push(`动效备注 ${S.mv.length} 条`);
  if (j.voice_adjust) parts.push(`配音调整 ${Object.keys(j.voice_adjust).length} 句`);
  return `工作台意见（${parts.join("，")}）。文案写回 timing.json 用 vk pages script --apply；其余字段是风格选择、分镜意见、动效备注：\n\n\`\`\`json\n${JSON.stringify(j, null, 1)}\n\`\`\`\n`;
}
function toast(s) { const t = $("#toast"); t.textContent = s; t.classList.add("on"); setTimeout(() => t.classList.remove("on"), 1800); }
let live = false, pollT = null;
const setSt = (t, c) => { const e = $("#st"); e.textContent = t; e.className = "st " + (c || ""); e.title = t; };
function setMode() { live = true; if ($("#pvf")) { $("#l-mv").innerHTML = ""; renderMV(); } $("#copy").textContent = "提交意见"; if (S.sent && !S.sent.done) { setSt("已入箱 · 待读取", "ok"); poll(); } }
function poll() {
  clearInterval(pollT);
  pollT = setInterval(async () => {
    try { const r = await (await fetch("/api/reply/"+S.sent.id, {cache: "no-store"})).json();
      if (r.status==="read") setSt("已读 · 等回执", "ok");
      if (r.at && S.sent && r.id===S.sent.id) { clearInterval(pollT); S.sent.done = 1; save(); setSt("助手：" + (r.text || "已处理"), "ok"); $("#rf").hidden = false; }
    } catch (e) {}
  }, 2000);
}
$("#rf").onclick = () => location.reload();
if (location.protocol.indexOf("http") === 0) fetch("/api/ping", {cache: "no-store"}).then(r => r.json()).then(j => { if (j && j.ok) setMode(); }).catch(() => {});
$("#copy").onclick = async () => {
  if (live) {
    try {
      const r = await (await fetch("/api/send", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(outJ())})).json();
      if (!r.ok) throw new Error(r.error || "失败");
      S.sent = {id: r.id, at: r.at}; save(); $("#rf").hidden = true; setSt("已入箱 · 待读取", "ok"); toast("已写入本地收件箱，未启动模型"); poll();
    } catch (e) { setSt("没送出去：" + e.message + "（服务停了？可以刷新页面改用复制）", "err"); }
    return;
  }
  const txt = out();
  try { await navigator.clipboard.writeText(txt); toast("已复制，粘回对话给助手"); }
  catch (e) { const ta = document.createElement("textarea"); ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast("已复制，粘回对话给助手"); }
};
renderText();
tab(D.tabs.some(t => t.k === S.tab) ? S.tab : D.tabs.find(t => t.k === D.latest) ? D.latest : "text");
"""


def build_page(data, title):
    j = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>工作台 · {E(title)}</title>'
            f'<style>{CSS}{EXTRA_CSS}</style></head><body>{BODY}<script>const D = {j};{JS}</script></body></html>\n')


def make_key(proj, rows):
    return f"vk-workbench:{proj.name}:{hashlib.md5(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:10]}"
