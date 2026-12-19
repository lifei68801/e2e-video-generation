"""② 文案台：一句一行，作者直接在网页里改口播、写画面描述和备注，改完一键复制回对话；再用 --apply 写回 timing.json。

    vk pages script [项目] [--limit 90]       # 出 pages/script-desk.html
    vk pages script [项目] --apply 改稿.json   # 把文案台导出的内容写回 materials/timing.json（- 表示从标准输入读）

页面：
- 每句一行：幕（可改）、口播、「这一屏大致画什么」（写进 timing 的 shot，分镜照它做）、给助手 的备注；
  有 pages/frames/NNN.png（分镜页存下的截图）就在左边显示当前画面。
- 顶部按语速估算总时长，给了 --limit 就画上限线；每句标「原稿 / 改过」，可一键用回原稿。
- 改动存在浏览器本地；「复制意见」复制一段带 JSON 的文字，粘回对话即可。
写回规则：口播或句子增删变了，就按估算语速从头重排时间（配音后 vk voice 会按真实时长再排一次）；只改画面描述和备注不动时间。
备注存在每句的 "note" 字段，只给 agent 看，不上屏、不配音。
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path

E = html.escape
CPS = 6.2          # 配音实测语速：每秒 6.2 字（只算开口）
EDGE = 0.37        # 每句首尾静音
COMMA = 0.38       # 句内每个标点停顿
PAUSE = 0.25       # 句间留白（同 vk voice）
SCENE_GAP = 0.5    # 每幕首句前留白（同 vk voice）
TAIL = 2.5         # 最后一句后留白（同 vk voice）


def chars(s):
    """汉字一个算一个；英文单词、数字一串算一个（念起来大约一个字的时长）。"""
    return sum(1 for c in s if "\u4e00" <= c <= "\u9fff") + len(re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?", s))


def est(s):
    if not s.strip():
        return 0.0
    p = len(re.findall(r"[，,、：:；;。？！?!]", re.sub(r"[。？！?!]+\s*$", "", s)))
    return chars(s) / CPS + EDGE + COMMA * p


def thumb(png, w=360):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-vf", f"scale={w}:-2", "-q:v", "5", "-f", "image2pipe",
                        "-vcodec", "mjpeg", "-"], capture_output=True)
    return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode() if r.returncode == 0 and r.stdout else ""


CSS = """
:root{--bg:#f6f4ef;--card:#fff;--ink:#222;--mute:#888;--line:#e6e2da;--acc:#c8651b;--soft:#faf7f2;--chg:#fdf0d5;--bad:#b3261e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC","Noto Sans SC",sans-serif}
header{position:sticky;top:0;z-index:5;background:rgba(246,244,239,.95);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.hd{max-width:1280px;margin:0 auto;padding:14px 28px;display:flex;gap:24px;align-items:center}
h1{font-size:19px;margin:0;white-space:nowrap}.meter{flex:1}.mt{display:flex;justify-content:space-between;font-size:13px;color:var(--mute)}
.mt b{color:var(--ink);font-size:16px}.bar{position:relative;height:10px;background:#e8e4dc;border-radius:5px;overflow:hidden;display:flex;margin-top:4px}
.bar i{display:block;height:100%;border-right:1px solid #fff}.bar .lim{position:absolute;top:0;bottom:0;width:2px;background:var(--ink)}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:var(--card);border-radius:8px;padding:6px 12px;color:var(--ink)}
button:hover{border-color:#b9b4aa}button.pri{background:var(--ink);color:#fff;border-color:var(--ink)}
main{max-width:1280px;margin:0 auto;padding:18px 28px 120px}.tip{color:#666;font-size:13.5px;margin:0 0 16px}
.row{display:grid;grid-template-columns:36px 200px 1fr;gap:16px;background:var(--card);border:1px solid var(--line);border-left:5px solid var(--acc);border-radius:10px;padding:14px;margin-bottom:10px}
.row.chg{border-left-color:#d9a400}.num{font-weight:700;font-size:20px;color:var(--mute);text-align:center}
.th{width:200px;aspect-ratio:3/4;border-radius:6px;overflow:hidden;background:#ece8e1;display:flex;align-items:center;justify-content:center;color:var(--mute);font-size:12px;text-align:center;padding:8px}
.th.none{aspect-ratio:auto;height:64px}.th img{width:100%;height:100%;object-fit:cover;display:block}.body{display:flex;flex-direction:column;gap:8px;min-width:0}
.top{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px;color:var(--mute)}
select{font:inherit;font-size:13px;border:1px solid var(--line);border-radius:6px;padding:2px 6px;background:var(--soft)}
.tag{font-size:12px;padding:1px 8px;border-radius:999px;background:#eeebe5}.tag.chg{background:var(--chg);color:#8a5a00}
.sp{flex:1}.top button{font-size:12px;padding:2px 8px}
label{font-size:12px;color:var(--mute);display:block;margin-bottom:2px}
textarea{width:100%;font:inherit;border:1px solid var(--line);border-radius:8px;padding:8px 10px;resize:vertical;background:#fff}
textarea.say{font-size:20px;line-height:1.5}textarea.shot{background:var(--soft)}textarea.note{background:#fffdf6;font-size:14px}
.two{display:grid;grid-template-columns:1.3fr 1fr;gap:10px}.orig{font-size:13px;color:var(--mute)}.orig s{color:#aaa}
#add{margin-top:6px}.toast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:var(--ink);color:#fff;padding:10px 18px;border-radius:10px;opacity:0;transition:.2s}
.toast.on{opacity:1}
"""

JS = r"""
const $ = s => document.querySelector(s);
const esc = s => (s||"").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const chars = s => [...(s||"")].filter(c => c >= "\u4e00" && c <= "\u9fff").length + ((s||"").match(/[A-Za-z]+|\d+(?:\.\d+)?/g) || []).length;
const est = s => { s = (s||"").trim(); if (!s) return 0; const p = (s.replace(/[。？！?!]+$/, "").match(/[，,、：:；;。？！?!]/g) || []).length; return chars(s) / D.cps + D.edge + D.comma * p; };
const init = () => D.rows.map(r => ({...r}));
let rows; try { rows = JSON.parse(localStorage.getItem(D.key)) || init(); } catch (e) { rows = init(); }
const save = () => { try { localStorage.setItem(D.key, JSON.stringify(rows)); } catch (e) {} };
const orig = r => r.from ? D.rows.find(x => x.from === r.from) : null;
const changed = r => { const o = orig(r); return !o || o.text !== r.text || o.shot !== r.shot || o.scene !== r.scene || (r.note||"") !== (o.note||""); };
function meter() {
  const tot = rows.reduce((a, r) => a + est(r.text) + D.pause, 0) + D.tail;
  $("#tot").textContent = tot.toFixed(0);
  $("#tot").style.color = D.limit && tot > D.limit ? "var(--bad)" : "";
  $("#cnt").textContent = `${rows.length} 句 · 改过 ${rows.filter(changed).length} 句`;
  const W = Math.max(tot, D.limit || 0);
  const pal = ["#c8651b", "#2b5bd7", "#15803d", "#8e44ad", "#b45309", "#0e7490"];
  $("#bar").innerHTML = rows.map(r => `<i style="width:${(est(r.text)+D.pause)/W*100}%;background:${pal[D.scenes.findIndex(s=>s.id===r.scene)%pal.length]||"#999"}"></i>`).join("")
    + (D.limit ? `<span class="lim" style="left:${D.limit/W*100}%"></span>` : "");
  document.querySelectorAll(".row").forEach((el, i) => {
    const r = rows[i]; el.classList.toggle("chg", changed(r));
    el.querySelector(".est").textContent = est(r.text).toFixed(1) + " 秒";
    const t = el.querySelector(".tag"); t.className = "tag" + (changed(r) ? " chg" : ""); t.textContent = !r.from ? "新加的" : changed(r) ? "改过" : "原稿";
  });
}
function render() {
  $("#list").innerHTML = rows.map((r, i) => {
    const o = orig(r), img = r.from && D.frames[r.from];
    const opts = D.scenes.map(s => `<option value="${s.id}"${s.id===r.scene?" selected":""}>${esc(s.name||s.id)}</option>`).join("");
    return `<div class="row" data-i="${i}"><div class="num">${i+1}</div>
      <div class="th${img ? "" : " none"}">${img ? `<img src="${img}">` : (D.anyFrame ? "这句没截图" : "还没有画面<br>出分镜后这里显示截图")}</div>
      <div class="body"><div class="top"><select data-k="scene">${opts}</select><span class="tag"></span><span class="est"></span><span class="sp"></span>
        ${o ? `<button data-a="back" title="口播、画面、备注都回到原稿">用回原稿</button>` : ""}<button data-a="ins">下面加一句</button><button data-a="del">删掉</button></div>
        <div><label>口播（念出来的话，也是字幕）</label><textarea class="say" rows="2" data-k="text">${esc(r.text)}</textarea>
          ${o && o.text !== r.text ? `<div class="orig">原稿：<s>${esc(o.text)}</s></div>` : ""}</div>
        <div class="two"><div><label>这一屏大致画什么</label><textarea class="shot" rows="2" data-k="shot" placeholder="${i ? "" : "例：左边原图，右边一条曲线随口播往上走"}">${esc(r.shot)}</textarea></div>
          <div><label>备注（只给助手 看，不上屏）</label><textarea class="note" rows="2" data-k="note" placeholder="${i ? "" : "例：这句数字再核一下出处"}">${esc(r.note)}</textarea></div></div>
      </div></div>`;
  }).join("");
  meter();
}
$("#list").addEventListener("input", e => { const k = e.target.dataset.k; if (!k) return; rows[+e.target.closest(".row").dataset.i][k] = e.target.value; save(); meter(); });
$("#list").addEventListener("change", e => { if (e.target.dataset.k === "scene") { save(); meter(); } });
$("#list").addEventListener("click", e => {
  const a = e.target.dataset.a; if (!a) return; const i = +e.target.closest(".row").dataset.i, r = rows[i];
  if (a === "back") rows[i] = {...orig(r)};
  if (a === "ins") rows.splice(i + 1, 0, {from: null, scene: r.scene, text: "", shot: "", note: ""});
  if (a === "del" && confirm(`删掉第 ${i+1} 句？`)) rows.splice(i, 1);
  save(); render();
});
$("#add").onclick = () => { rows.push({from: null, scene: rows.length ? rows[rows.length-1].scene : (D.scenes[0]||{}).id, text: "", shot: "", note: ""}); save(); render(); };
$("#reset").onclick = () => { if (confirm("丢掉本页所有改动，回到原稿？")) { rows = init(); save(); render(); } };
function toast(s) { const t = $("#toast"); t.textContent = s; t.classList.add("on"); setTimeout(() => t.classList.remove("on"), 1800); }
$("#copy").onclick = async () => {
  const out = {vk: "script-desk", project: D.project, lines: rows.filter(r => r.text.trim()).map(r => ({from: r.from, scene: r.scene, text: r.text.trim(), shot: (r.shot||"").trim(), note: (r.note||"").trim()}))};
  const n = rows.filter(changed).length;
  const txt = `文案台改完了（${out.lines.length} 句，改过 ${n} 句），写回 timing.json：\n\n\`\`\`json\n${JSON.stringify(out, null, 1)}\n\`\`\`\n`;
  try { await navigator.clipboard.writeText(txt); toast("已复制，粘回对话就行"); }
  catch (e) { const ta = document.createElement("textarea"); ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast("已复制"); }
};
render();
"""


def build(proj, a, load_lines, load_series, brief_field):
    d, lines = load_lines(proj)
    cfg = load_series(proj)
    title = a.title or brief_field(proj, "主题") or proj.name
    scenes = [{"id": s["id"], "name": s.get("name", s["id"])} for s in d["scenes"] if s["id"] != "outro"]
    fd = proj / "pages/frames"
    frames = {}
    for l in lines:
        f = fd / f"{l['n']:03d}.png"
        if f.exists():
            frames[l["n"]] = thumb(f)
    rows = [{"from": l["n"], "scene": l.get("scene", ""), "text": l["text"], "shot": l.get("shot", ""), "note": l.get("note", "")} for l in lines]
    data = {"project": proj.name, "key": f"vk-script-desk:{proj.name}:{hashlib.md5(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:10]}",
            "rows": rows, "scenes": scenes, "frames": frames, "anyFrame": bool(frames), "cps": CPS, "edge": EDGE, "comma": COMMA, "pause": PAUSE, "tail": TAIL, "limit": a.limit or 0}
    lim = f" · 上限 {a.limit:g} 秒" if a.limit else ""
    body = f"""<header><div class="hd"><h1>文案台 · {E(title)}</h1>
<div class="meter"><div class="mt"><span>预计全长 <b id="tot">0</b> 秒{lim}（按配音实测每秒 {CPS:g} 字 + 句首尾和标点停顿估，配音后以真实时长为准）</span><span id="cnt"></span></div><div class="bar" id="bar"></div></div>
<div><button id="reset">恢复原稿</button> <button id="copy" class="pri">复制意见</button></div></div></header>
<main><p class="tip">直接在框里改：口播是念出来的话；「这一屏大致画什么」写个大概就行，分镜会照它做；备注只给助手 看。
改动自动存在本浏览器。改完点右上「复制意见」，粘回对话。</p>
<div id="list"></div><button id="add">+ 在最后加一句</button></main><div class="toast" id="toast"></div>
<script>const D = {json.dumps(data, ensure_ascii=False)};{JS}</script>"""
    f = proj / "pages/script-desk.html"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>文案台 · {E(title)}</title>'
                 f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body>{body}</body></html>\n',
                 encoding="utf-8")
    print(f"-> {f}")
    return f


def read_export(src):
    txt = sys.stdin.read() if src == "-" else Path(src).read_text(encoding="utf-8")
    i, j = txt.find("{"), txt.rfind("}")
    if i < 0 or j < 0:
        sys.exit("没找到 JSON：粘的是文案台「复制意见」的内容吗？")
    out = json.loads(txt[i:j + 1])
    if out.get("vk") != "script-desk" or not isinstance(out.get("lines"), list):
        sys.exit("这不是文案台导出的内容（缺 vk=script-desk / lines）")
    return out


def apply(proj, src):
    out = read_export(src)
    tpath = proj / "materials/timing.json"
    d = json.loads(tpath.read_text(encoding="utf-8"))
    body = [l for l in d["lines"] if l.get("scene") != "outro"]
    outro_lines = [l for l in d["lines"] if l.get("scene") == "outro"]
    ids = {s["id"] for s in d["scenes"]}
    new = []
    va = {str(k): v for k, v in (out.get("voice_adjust") or {}).items()}   # 工作台「配音」tab：按原句号给的语速/音调/情绪/句后停顿/意见
    for x in out["lines"]:
        if x["scene"] not in ids:
            sys.exit(f"幕 {x['scene']!r} 不在 timing.json 里")
        base = dict(body[x["from"] - 1]) if x.get("from") and 0 < x["from"] <= len(body) else {}
        base.update(scene=x["scene"], text=x["text"])
        if x.get("from") and str(x["from"]) in va:
            v = {k: w for k, w in va[str(x["from"])].items() if k in ("tempo", "pitch", "emotion", "pause", "note") and w not in (None, "")}
            if v.get("tempo") == 1: v.pop("tempo")
            if v.get("pitch") == 0: v.pop("pitch")
            if v: base["voice"] = v
            else: base.pop("voice", None)
        for k in ("shot", "note"):
            if x.get(k):
                base[k] = x[k]
            else:
                base.pop(k, None)
        new.append(base)
    retime = [(l.get("scene"), l["text"]) for l in body] != [(l["scene"], l["text"]) for l in new]
    # 幕的顺序跟着句子走；没有句子的幕（除 outro）去掉
    order = list(dict.fromkeys(l["scene"] for l in new))
    if retime:
        cur, prev = 0.0, None
        for l in new:
            if prev is not None:
                cur += SCENE_GAP if l["scene"] != prev else PAUSE
            l["t"], l["end"] = round(cur, 2), round(cur + est(l["text"]), 2)
            cur, prev = l["end"], l["scene"]
        total = round(cur + TAIL, 2)
        sc = {s["id"]: s for s in d["scenes"]}
        scenes = []
        for i, sid in enumerate(order):
            ls = [l for l in new if l["scene"] == sid]
            t0 = 0.0 if i == 0 else round(ls[0]["t"] - SCENE_GAP / 2, 2)
            scenes.append({**sc[sid], "t0": t0})
        for i, s in enumerate(scenes):
            s["dur"] = round((scenes[i + 1]["t0"] if i + 1 < len(scenes) else total) - s["t0"], 2)
        if "outro" in sc:      # 片尾幕挪到新总长之后，时长不变
            o = dict(sc["outro"]); shift = total - o["t0"]
            o["t0"] = total
            for l in outro_lines:
                l["t"], l["end"] = round(l["t"] + shift, 2), round(l["end"] + shift, 2)
            scenes.append(o)
            total = round(total + o["dur"], 2)
        d["scenes"], d["total"] = scenes, total
    d["lines"] = new + outro_lines
    tpath.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    nch = sum(1 for l in new if l.get("note"))
    print(f"-> {tpath}：{len(new)} 句" + (f"，按估算语速重排了时间，总长 {d['total']} 秒" if retime else "，时间没动（只改了画面描述/备注）")
          + (f"；{nch} 句带备注" if nch else ""))
    for i, l in enumerate(new, 1):
        if l.get("voice"):
            print(f"   配音 第 {i} 句：{json.dumps(l['voice'], ensure_ascii=False)}")
    if any(l.get("voice") for l in new):
        print("   配音调整要重配才生效：vk voice（只有音调、情绪变了的句子会花钱，语速和停顿在本机处理）")
    if nch:
        for i, l in enumerate(new, 1):
            if l.get("note"):
                print(f"   备注 第 {i} 句：{l['note']}")
    if retime and (proj / "tools/sync-timing.mjs").exists():
        r = subprocess.run(["node", "tools/sync-timing.mjs"], cwd=proj, capture_output=True, text=True)
        print("   已跑 sync-timing" if r.returncode == 0 else f"   sync-timing 失败：{r.stderr[-400:]}")
    if retime:   # 预览和工作台跟着新稿子刷新，免得工作台还显示旧句子
        if (proj / "tools/build-preview.mjs").exists():
            r = subprocess.run(["node", "tools/build-preview.mjs"], cwd=proj, capture_output=True, text=True)
            print("   已重建 preview.html" if r.returncode == 0 else f"   重建预览失败（可再跑 node tools/build-preview.mjs）：{r.stderr[-300:]}")
        if (proj / "workbench.html").exists():
            subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "pages.py"), "workbench", str(proj)], capture_output=True)
            print("   已刷新工作台")
