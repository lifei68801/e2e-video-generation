// 主工作台沿用原有素材、审稿、试听、图文组件。七步共用项目收件箱，不在网页执行模型命令。
const stages = [
  ["mat", "收集素材", "收集原始资料，给事实和数字标出处。"],
  ["doc", "写文案", "先用一句话讲清问题，再把口播逐句写下来。"],
  ["sty", "定风格", "用同一段口播比较构图、信息密度和运动节奏。"],
  ["sb", "分镜", "把口播和真实画面放在一起看，标出每个镜头需要改的地方。"],
  ["mv", "动效", "先审开头，再看整片。动效定稿后按需配音，复核声音和画面。"],
  ["cover", "封面", "检查竖版、横版的主体和标题，再核对发布文案。"],
  ["pub", "渲染", "核对成片和声音。母版与交付文件分开展示。"]
];
let serial = 0, receiptTimer, receiptSeq = 0;
const target = $("#target");
target.value = localStorage.getItem("studio:target") === "claude" ? "claude" : "gpt-6.3-astra";
target.onchange = () => {localStorage.setItem("studio:target", target.value); updateSendCount();};
const tabsVideo = w => {
  const have = [w.facts.length || w.materials.some(f => /^(assets|materials)\//.test(f.path) && !/facts\.md|scene.example/.test(f.path)),
    w.script.scenes.length, w.styles.length, w.board_page || w.boards.length, w.preview, w.covers.length, w.videos.length];
  return stages.map(([k, n], i) => ({k, n, ready: !!have[i]}));
};
async function api(url, data) {
  const options = data === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json", "X-EVG-Studio":"1"}, body:JSON.stringify(data)};
  const res = await fetch(url, options);
  const obj = await res.json();
  if (!res.ok) throw Error(obj.error || "请求没有完成");
  return obj;
}
function jump(k) {
  stopPlay(); clearInterval(AFTER.mvTimer);
  if (k === "vo") { k = "mv"; store.set("motionTab","voice"); }
  if (!tabsFor(W).some(t => t.k === k)) k = "mat";
  tab = k; store.set("tab", tab); renderTabs(); show(tab); updateSendCount();
}
function stageTools(k) {
  const i = stages.findIndex(s => s[0] === k);
  const next = stages[i+1], prev = stages[i-1];
  const note = store.get("note:"+k, "");
  return `<section class="step">
    <div><strong>${stages[i][1]}</strong><span class="hint">${stages[i][2]}</span></div>
    <nav>${prev ? `<button data-goto="${prev[0]}">← ${prev[1]}</button>` : ""}
    ${next ? `<button data-goto="${next[0]}">${next[1]} →</button>` : ""}</nav>
    <textarea id="stageNote" maxlength="5000" rows="1" placeholder="给这一步留意见、补链接或交代要做什么。仅保存在本机，提交后才会进收件箱。">${E(note)}</textarea>
  </section>`;
}
function bindStage(k) {
  $$("[data-goto]").forEach(b => b.onclick = () => jump(b.dataset.goto));
  $("#stageNote").oninput = e => {store.set("note:"+k, e.target.value); updateSendCount();};
  $$("[data-asset]").forEach(b => b.onclick = () => openFile("text",b.dataset.asset));
  $$("[data-voice]").forEach(b => b.onclick = () => {store.set("motionTab",b.dataset.voice); jump("mv");});
  $$("textarea[data-frame]").forEach(b => b.oninput = () => {
    const notes = store.get("frames", {});
    if (b.value.trim()) notes[b.dataset.frame] = b.value.trim(); else delete notes[b.dataset.frame];
    store.set("frames", notes); updateSendCount();
  });
  if ($("#draftText")) $("#draftText").oninput = e => {store.set("draft",e.target.value); updateSendCount();};
}
function paneWriting() {
  const original = W.script.scenes.flatMap(s => s.lines.map(l => l.text)).join("\n");
  const own = store.get("draft", null);
  return `<details class="writer" ${!original || own !== null ? "open" : ""}>
    <summary>${original ? "编辑口播草稿" : "起草口播"} · 一句一行</summary>
    <textarea id="draftText" rows="7" placeholder="从第一句话开始写。">${E(own ?? original)}</textarea>
    <small>草稿保存在本机。提交后由助手比对原稿，保留已有时间轴和画面说明。</small></details>` +
    (original ? paneDoc() : "");
}
function paneBoards() {
  const bd = W.boards || [], list = W.script.scenes.flatMap(s => s.lines), notes = store.get("frames", {});
  AFTER.sb = () => $$(".sceneFrame img").forEach(im => im.onclick = () => openFile("image", im.dataset.p));
  const full = W.board_page ? `<button class="wideBtn" data-asset="${E(W.board_page)}">查看完整分镜页 ↗</button>` : "";
  return full + (bd.length ? bd.map((f,i) => {
    const num = /^pages\/frames\/(\d+)\.png$/.exec(f.path);
    const ln = f.at!=null ? {text:f.caption} : num ? list[Number(num[1])-1] : bd.length === list.length ? list[i] : null;
    return `<div class="sceneFrame"><img data-p="${E(f.path)}" src="${F(f.path)}" loading="lazy"><div>
      <small>${f.at!=null ? f.at+" 秒" : num ? "第 "+Number(num[1])+" 句" : E(f.name)}</small>
      <p>${E(ln?.text || "")}</p><p class="hint">${E((ln?.shots || []).join(" "))}</p>
      <textarea rows="2" data-frame="${E(f.path)}" placeholder="这一镜哪里需要改？">${E(notes[f.path])}</textarea></div></div>`;
  }).join("") : full ? "" : empty("等分镜截图", "把真实镜头的截图放到 pages/frames/，用 001.png 对应第一句。"));
}
function paneMotion() {
  const voice = store.get("motionTab","motion") === "voice";
  return `<div class="switch"><button class="${voice?"":"pri"}" data-voice="motion">动效预览</button>
    <button class="${voice?"pri":""}" data-voice="voice">配音与停顿 · ${W.voice.filter(v=>v.audio).length}/${W.voice.length}</button></div>` +
    (voice ? paneVo() : paneMv());
}
function paneCover() {
  AFTER.cover = () => {
    $$(".covers img").forEach(im => im.onclick = () => openFile("image",im.dataset.p));
    $$(".copy button").forEach(b => b.onclick = () => navigator.clipboard.writeText($("pre",b.closest(".copy")).innerText).then(()=>toast("已复制")));
  };
  return panePub(true);
}
function paneRender() {
  const file = (v,final) => `<article class="film"><div><strong>${final?"成片文件":"未标为成片"}</strong> · ${E(v.path)}
    <small>${(v.size/1048576).toFixed(1)} MB</small></div><video src="${F(v.path)}" controls preload="metadata"></video></article>`;
  return (W.videos.length ? W.videos.map(v=>file(v,true)).join("") : empty("还没有最终成片", "确认带人声的整片预览和封面后，渲染母版、混音，再验收最终文件。")) +
    (W.drafts.length ? `<details class="writer"><summary>其他渲染文件（${W.drafts.length}）</summary>${W.drafts.map(v=>file(v,false)).join("")}</details>` : "");
}
function feedback() {
  const notes = Object.fromEntries(stages.map(([k])=>[k,store.get("note:"+k,"").trim()]).filter(([,v])=>v));
  const data = {target:target.value,stage:tab,stage_name:stages.find(s=>s[0]===tab)[1],notes,
    style:store.get("style",""), storyboard_notes:store.get("frames",{}),
    annotations:anns(), decisions:decisions(), pauses:store.get("gaps",{}), update:store.get("syncreq",[])};
  const draft = store.get("draft",null);
  if (draft !== null) data.proposed_script = draft;
  return data;
}
// 切换工序不会重提上一轮指令。保留浏览器草稿，只提交变化的部分。
function pendingFeedback() {
  const data=feedback(), fingerprint=JSON.stringify(data);
  let prior=store.get("submitted",null);
  if (!prior || prior.target!==data.target) prior={};
  let changed=false;
  for (const key of ["notes","storyboard_notes","decisions","pauses"]) {
    const old=prior[key]||{};
    const added=Object.fromEntries(Object.entries(data[key]).filter(([k,v])=>JSON.stringify(v)!==JSON.stringify(old[k])));
    const removed=Object.keys(old).filter(k=>!Object.hasOwn(data[key],k));
    if(removed.length) data["removed_"+key]=removed;
    data[key]=added;
    if (Object.keys(added).length || removed.length) changed=true;
  }
  for (const key of ["proposed_script","annotations","style","update"]) {
    const val=data[key];
    if (JSON.stringify(val)===JSON.stringify(prior[key]) || (!(key in prior) && !val?.length)) delete data[key];
    else changed=true;
  }
  return {changed,data,fingerprint};
}
async function readReceipt() {
  const last = store.get("receipt",null), id=cur.id, seq=++receiptSeq;
  clearTimeout(receiptTimer);
  $("#receipt").hidden = !last;
  if (!last) return;
  try {
    const state = await api("/api/receipt/"+id+"/"+last.id);
    if (id !== cur.id || seq !== receiptSeq) return;
    const labels = {queued:"已入箱，等助手读取",read:"已读，等回执",replied:"助手已回复",unknown:"未找到这条消息"};
    $("#reply").textContent=(last.target === "claude"?"Claude Code":"GPT-6.3 Astra")+" · "+labels[state.status]+(state.text?"　"+state.text:"");
    if (["read","queued"].includes(state.status)) receiptTimer=setTimeout(readReceipt,6000);
  } catch { if(id===cur.id) $("#reply").textContent="暂时读不到回执，请刷新重试"; }
}
$("#refresh").onclick = () => openWork(cur.id,tab);
$("#handoff").onclick = async () => {
  const last = store.get("receipt",null);
  if (!last) return;
  const msg = `用 e2e-video-generation 处理「${W.name}」项目的消息。目标助手 ${last.target}。\n请执行以下命令读取要求，先核对已有文件，只做请求的步骤。付费、发布操作需要另行确认。\n${last.command}\n处理完后回复\n${last.command} --reply "说明实际结果"`;
  try { await navigator.clipboard.writeText(msg); toast("已复制给助手的交接指令"); }
  catch { window.prompt("复制交接指令",msg); }
};
$("#send").onclick = async () => {
  if (!W || W.kind !== "video") return;
  const {changed,data,fingerprint}=pendingFeedback(), id=cur.id, button=$("#send");
  if (!changed) {
    $("#stageNote").focus();
    return toast(store.get("submitted","")?"已提交过，没有新改动":"请先写下这一步的要求或选择风格");
  }
  button.disabled=true;
  try {
    const res=await api("/api/send/"+id, data);
    localStorage.setItem("studio:"+id+":receipt",JSON.stringify({...res,target:data.target}));
    localStorage.setItem("studio:"+id+":submitted",fingerprint);
    if(id===cur.id) {readReceipt(); updateSendCount(); toast("已写入项目收件箱，未启动模型");}
  } catch(e) {toast(e.message);} finally {button.disabled=false;}
};
const createDialog=$("#create");
$("#new").onclick=()=>{ $("#createError").textContent=""; createDialog.showModal(); };
$("#cancelCreate").onclick=()=>createDialog.close();
$("#startWork").onsubmit=async e=>{
  e.preventDefault(); const form=e.target, submit=$("#confirmCreate"); submit.disabled=true;
  try {
    const fields=Object.fromEntries(new FormData(form));
    const r=await api("/api/new",fields);
    localStorage.setItem("studio:"+r.id+":note:mat",JSON.stringify("围绕「"+fields.title.trim()+"」收集素材并列出处。"+fields.direction.trim()));
    createDialog.close(); form.reset(); filter="视频"; localStorage.setItem("studio:filter",filter); $("#q").value="";
    history.replaceState(null,"","#w="+r.id+"&tab=mat");
    await loadWorks();
  } catch(err) {$("#createError").textContent=err.message;} finally {submit.disabled=false;}
};
