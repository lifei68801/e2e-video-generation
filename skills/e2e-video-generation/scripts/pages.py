#!/usr/bin/env python3
"""每道工序交给人看的页面。都是单文件 HTML（图片内嵌），写到 <项目>/pages/，双击就能看。

    vk pages overview   [项目] [--title 片名]       # ①② 选题概览：一句话主线、事实表、幕列表、预计时长、逐句稿子
    vk pages script     [项目] [--limit 秒]         # ② 文案台：网页里改口播、写画面描述和备注，复制回对话（--apply 写回）
    vk pages storyboard [项目] [--max 10] [--all] [--video 成片.mp4]
                                                   # ③ 分镜页：定表达风格。开头密、往后每幕抽关键句，默认 ≤10 张
    vk pages styles     [项目] --init A,B,C | --variants A,B,C
                                                   # ③ 前置：三版表达风格只做开头 2～3 句，并排比较，作者三选一
    vk pages workbench  [项目]                       # 工作台：所有工序的页面在一个页面里切 tab（其他 vk pages / vk preview 跑完自动刷新）
    vk pages panel      [项目]                       # ④ 试映报告：vk viewer panel 存下的各角色原话 + 「哪句被几个人点名」

数据从哪来：
- overview：BRIEF.md 的「- 主题：」「- 主线：」两行，series.json 的 viewer_persona，materials/facts.md 的第一张表，
  materials/timing.json 的幕和句（② 定稿时重出一次，页尾列逐句稿子）。
- script：materials/timing.json 的逐句稿子（含 shot / note），有 pages/frames/ 截图就一起显示；详见 script_desk.py。
- storyboard：默认用 `hyperframes snapshot --at <句中点>` 从项目里的真实 composition 截图（不用先渲染）；
  给 --video 就改从成片取帧。只截关键句：开头 15 秒内的句子都截（最多 4 张），之后每幕抽一句，
  timing 里写 "key": true 的句子必截，总数不超过 --max；--all 每句都截。
  没截的句子以灰字列在两张图之间，读稿不断。timing.json 每句可写 "shot"（这一屏怎么动），显示在口播下面。
  截到的原图另存 pages/frames/NNN.png（NNN 是句号），试映直接用：vk viewer panel materials/timing.json --png pages/frames/*.png
- styles：风格变体是主项目下 styles/<字母>/ 里的三份完整项目副本（materials 软链回主项目，稿子只有一份），
  各自改 assets/evg-vars.css 和 compositions/*.html；STYLE.json 写 {"name": 短名字, "desc": 一句话风格}。
  只截开头 2～3 句（默认 --frames 3，取 15 秒内最先的句子）的句中点，按句对齐成行、三版并排。
- panel：先跑 `vk viewer panel materials/timing.json [--video …]`，它会把各角色的原话存到 pages/panel.json。
"""
from __future__ import annotations

import argparse
import artifacts
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import TEMPLATES, find_project, hf_cmd, load_series, require_local_gsap, without_preview  # noqa: E402
import idcheck  # noqa: E402

TPL = TEMPLATES / "pages"
CPS = 4.5   # 没配音时按每秒约 4.5 字估时长（和 viewer_check 一致）
E = html.escape


def page(name, title, body):
    css = (TPL / "page.css").read_text(encoding="utf-8")
    return (f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>{E(title)}</title>'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{css}</style></head>'
            f'<body class="{name}"><div class="w">{body}</div></body></html>\n')


CAPTURE = None      # 工作台把各页面的 HTML 收进这个 dict 而不落盘


def write(proj, name, title, body):
    if CAPTURE is not None:
        CAPTURE[name] = page(name, title, body)
        return None
    f = proj / "pages" / f"{name}.html"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(page(name, title, body), encoding="utf-8")
    print(f"-> {f}")
    return f


def brief_field(proj, key):
    f = proj / "BRIEF.md"
    if not f.exists():
        return ""
    m = re.search(rf"^- {key}：(.+)$", f.read_text(encoding="utf-8"), re.M)
    v = m.group(1).strip() if m else ""
    return "" if "{" in v else v          # 还是模板占位就当没写


def load_lines(proj):
    d = json.loads((proj / "materials/timing.json").read_text(encoding="utf-8"))
    lines, cur = [], 0.0
    for l in (x for x in d["lines"] if x.get("scene") != "outro"):
        if "t" in l and "end" in l:
            t, end, est = float(l["t"]), float(l["end"]), False
        else:
            n = sum(1 for c in l["text"] if not c.isspace() and not re.match(r"[，。！？、；：,.!?;:]", c))
            t, end, est = cur, cur + max(1.0, n / CPS), True
        cur = end
        lines.append({**l, "n": len(lines) + 1, "t": t, "end": end, "est": est})
    return d, lines


def header(proj, cfg, title, kind):
    W, H = cfg.get("canvas", [1080, 1440])
    tag = " · ".join(x for x in (kind, f"{cfg.get('name', '')} 第 {cfg.get('episode', '')} 期".strip(), f"{W}×{H}") if x)
    return f'<h1>{E(title)}</h1><div class="tag">{E(tag)}</div>'


def md_inline(s):
    s = E(s.strip())
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    # 网址缩成域名，可点
    return re.sub(r"https?://([^/\s）)]+)[^\s）)]*", lambda m: f'<a href="{m.group(0)}">{m.group(1)}</a>', s)


def parse_facts(f):
    """返回 (表头, 行, 表外的段落)。只取第一张表。"""
    if not f.exists():
        return [], [], []
    head, rows, notes, in_tab, done = [], [], [], False, False
    for ln in f.read_text(encoding="utf-8").splitlines():
        if ln.startswith("|") and not done:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if not in_tab:
                head, in_tab = cells, True
            elif not set("".join(cells)) <= set("-: "):
                if any(c for c in cells[1:]):
                    rows.append(cells)
            continue
        if in_tab:
            done = True
        if ln.strip() and not ln.startswith("#") and done:
            notes.append(ln.strip())
    return head, rows, notes


# ---------------------------------------------------------------- ① 选题概览
def overview(proj, a):
    cfg = load_series(proj)
    d, lines = load_lines(proj)
    title = a.title or brief_field(proj, "主题") or cfg.get("title") or proj.name
    main = brief_field(proj, "主线")
    head, rows, notes = parse_facts(proj / "materials/facts.md")
    est = any(l["est"] for l in lines)
    total = lines[-1]["end"] if est and lines else d.get("total", 0)
    b = header(proj, cfg, title, "选题概览")
    b += (f'<div class="main"><b>一句话主线：</b>{E(main)}</div>' if main
          else '<div class="main warn">主线还没写：在 BRIEF.md 的「- 主线：」那一行写一句话。</div>')
    persona = cfg.get("viewer_persona", "")
    if persona:
        b += f'<div class="sub"><b>观众：</b>{E(persona)}</div>'
    b += '<div class="cols"><div><h2>事实表（口播和上屏只用这些）</h2>'
    if rows:
        b += "<table><tr>" + "".join(f"<th>{E(h)}</th>" for h in head) + "</tr>"
        b += "".join("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
        b += "".join(f'<p class="note">{md_inline(n)}</p>' for n in notes)
    else:
        b += '<p class="warn">materials/facts.md 还是空的：每个上屏和进口播的数字先在这里登记出处。</p>'
    b += "</div><div><h2>幕列表</h2><div class=\"sc\">"
    for i, s in enumerate(x for x in d["scenes"] if x["id"] != "outro"):
        n = sum(1 for l in lines if l.get("scene") == s["id"])
        dur = sum(l["end"] - l["t"] for l in lines if l.get("scene") == s["id"]) if est else s.get("dur", 0)
        b += f'<div><span>{i + 1} {E(s.get("name", s["id"]))}<i>{n} 句</i></span><b>{dur:.1f} s</b></div>'
    b += (f'</div><div class="tot">预计总时长 <span>{total:.1f}</span> 秒'
          f'{"<em>（还没配音，按每秒 4.5 字估）</em>" if est else ""}</div></div></div>')
    if lines and not getattr(a, "no_script", False):   # ② 审稿时同一页再看一遍逐句稿子
        b += '<h2>逐句稿子</h2><table class="script"><tr><th>#</th><th>幕</th><th>时间</th><th>口播</th></tr>'
        b += "".join(f'<tr><td>{l["n"]}</td><td>{E(l.get("scene", ""))}</td><td>{l["t"]:.1f}–{l["end"]:.1f} s</td>'
                     f'<td>{E(l["text"])}</td></tr>' for l in lines) + "</table>"
    return write(proj, "overview", f"选题概览 · {title}", b)


# ---------------------------------------------------------------- ③ 分镜页
def snap(proj, mids, td):
    """用 hyperframes snapshot 从真实 composition 截图；返回和 mids 一一对应的 png 路径。"""
    require_local_gsap(proj)
    dups = idcheck.duplicate_ids(proj)
    if dups:
        sys.exit(idcheck.format_issues(dups))
    cmd = [*hf_cmd(proj), "snapshot", str(proj), "--at", ",".join(f"{t:.2f}" for t in mids),
           "--no-end", "--keep", "-o", td, "--json"]
    with without_preview(proj):
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"hyperframes snapshot 失败：\n{r.stdout[-1200:]}\n{r.stderr[-1200:]}")
    pngs = sorted(Path(td).glob("at-*.png"), key=lambda p: float(p.stem[3:-1]))
    if len(pngs) != len(mids):
        sys.exit(f"snapshot 只出了 {len(pngs)} 张，要 {len(mids)} 张；看 {td}")
    return pngs


def grab(video, mids, td):
    out = []
    for i, t in enumerate(mids):
        f = Path(td) / f"g{i:03d}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", str(f)], check=True)
        out.append(f)
    return out


def thumb(png, w=480):
    """缩成 jpg 内嵌，页面单文件、不太大。"""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-vf", f"scale={w}:-2", "-q:v", "4", "-f", "image2pipe",
                        "-vcodec", "mjpeg", "-"], capture_output=True, check=True)
    return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()


OPEN_SECS = 15     # 开头这段每句都截
OPEN_MAX = 4


def pick_keys(lines, cap):
    """开头密、往后疏：开头 15 秒每句（≤4），写了 key 的必选，再每幕补一句（幕多于名额时均匀抽），还有名额就补最长的空档。"""
    sel = {l["n"] for l in lines if l.get("key")}
    sel |= set([l["n"] for l in lines if l["t"] < OPEN_SECS][:OPEN_MAX])
    scenes = list(dict.fromkeys(l.get("scene") for l in lines))
    todo = [sc for sc in scenes if not any(l["n"] in sel for l in lines if l.get("scene") == sc)]
    room = cap - len(sel)
    if room > 0 and todo:
        if len(todo) > room:
            todo = [todo[round(i * (len(todo) - 1) / max(1, room - 1))] for i in range(room)] if room > 1 else [todo[len(todo) // 2]]
        for sc in todo:
            ls = [l for l in lines if l.get("scene") == sc]
            sel.add(ls[len(ls) // 2]["n"] if len(ls) > 2 else ls[0]["n"])
    while len(sel) < cap and len(sel) < len(lines):      # 补最长的空档
        ns = sorted(sel) + [len(lines) + 1]
        gaps = [(b - a, a, b) for a, b in zip([0] + ns[:-1], ns) if b - a > 1]
        if not gaps:
            break
        _, a, b = max(gaps)
        sel.add((a + b) // 2 if a else max(1, b // 2))
    return sorted(sel)   # 写了 key 的句子比名额多时全保留


def storyboard(proj, a):
    cfg = load_series(proj)
    _, lines = load_lines(proj)
    title = a.title or brief_field(proj, "主题") or proj.name
    keys = [l["n"] for l in lines] if a.all else pick_keys(lines, a.max)
    chosen = [l for l in lines if l["n"] in keys]
    mids = [round((l["t"] + l["end"]) / 2, 2) for l in chosen]
    with tempfile.TemporaryDirectory() as td:
        pngs = grab(a.video, mids, td) if a.video else snap(proj, mids, td)
        imgs = {l["n"]: thumb(p) for l, p in zip(chosen, pngs)}
        fd = proj / "pages/frames"            # 原图留一份，试映时直接喂给 vk viewer panel --png
        shutil.rmtree(fd, ignore_errors=True)
        fd.mkdir(parents=True)
        for l, p in zip(chosen, pngs):
            shutil.copy(p, fd / f"{l['n']:03d}.png")
    src = f"成片 {Path(a.video).name}" if a.video else "项目里的真实 composition（hyperframes snapshot）"
    b = header(proj, cfg, f"分镜页：{title}", "分镜")
    how = "每句一张" if a.all else f"开头 {OPEN_SECS} 秒每句一张，往后每幕抽一句"
    b += (f'<div class="main">这一页用来<b>定表达风格</b>：画面长什么样、怎么讲。{how}，共 {len(chosen)} 张，'
          f'截自{E(src)}。没截图的句子是灰字，整片动效会照同一种风格做。哪张不对直接说「第几句」。</div>')
    for l in lines:
        shot = l.get("shot", "")
        meta = f'第 {l["n"]} 句 · {E(l.get("scene", ""))} · {l["t"]:.1f}–{l["end"]:.1f} s{"（估算）" if l["est"] else ""}'
        if l["n"] in imgs:
            b += (f'<div class="r"><img src="{imgs[l["n"]]}" alt="第 {l["n"]} 句"><div>'
                  f'<div class="m">{meta}</div><div class="t">{E(l["text"])}</div>'
                  + (f'<div class="h">这一屏怎么动：{E(shot)}</div>' if shot else "") + "</div></div>")
        else:
            b += (f'<div class="skip"><span>{meta}</span>{E(l["text"])}'
                  + (f'<em>画面：{E(shot)}</em>' if shot else "") + "</div>")
    return write(proj, "storyboard", f"分镜页 · {title}", b)


# ---------------------------------------------------------------- ③ 前置：三版风格
STYLE_SKIP = {"styles", "pages", "renders", "node_modules", ".git", "materials", ".DS_Store"}


def style_dir(proj, v):
    return proj / "styles" / v


def styles_init(proj, variants):
    """把主项目复制成 styles/<字母>/（不带 styles、pages、renders、node_modules；materials 和 node_modules 链接回主项目）。"""
    for v in variants:
        d = style_dir(proj, v)
        if d.exists():
            print(f"已有 {d}，跳过（要重来先删掉它）")
            continue
        d.mkdir(parents=True)
        for x in proj.iterdir():
            if x.name not in STYLE_SKIP:
                (shutil.copytree if x.is_dir() else shutil.copy2)(x, d / x.name)
        link = d / "materials"
        try:
            link.symlink_to(Path("..") / ".." / "materials", target_is_directory=True)
        except OSError:
            # Windows without Developer Mode / admin cannot create symlinks.
            # A directory junction works there and behaves the same for this use.
            if os.name != "nt":
                raise
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str((proj / "materials").resolve())],
                check=True, capture_output=True, text=True,
            )
        modules = proj / "node_modules"
        if modules.is_dir():
            link = d / "node_modules"
            try:
                link.symlink_to(Path("..") / ".." / "node_modules", target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), str(modules.resolve())],
                    check=True, capture_output=True, text=True,
                )
        (d / "STYLE.json").write_text(json.dumps({"name": f"风格 {v}", "desc": "一句话说清这一版的配色、构图、动效、信息密度"},
                                                 ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"-> {d}（改它的 assets/evg-vars.css、compositions/*.html，再写 STYLE.json）")


def styles(proj, a):
    variants = [v.strip() for v in (a.init or a.variants or "A,B,C").split(",") if v.strip()]
    if a.init:
        return styles_init(proj, variants)
    cfg = load_series(proj)
    _, lines = load_lines(proj)
    title = a.title or brief_field(proj, "主题") or proj.name
    head = [l for l in lines if l["t"] < OPEN_SECS][:max(1, a.frames)] or lines[:max(1, a.frames)]
    mids = [round((l["t"] + l["end"]) / 2, 2) for l in head]
    dirs = {v: style_dir(proj, v) for v in variants}
    for v, d in dirs.items():
        if not (d / "index.html").exists():
            sys.exit(f"{d} 不是项目副本；先 vk pages styles {proj.name} --init {','.join(variants)}")
    imgs, meta = {}, {}
    fd = proj / "pages/frames-styles"
    shutil.rmtree(fd, ignore_errors=True)
    for v, d in dirs.items():
        sync = d / "tools/sync-timing.mjs"
        if sync.exists():
            subprocess.run(["node", "tools/sync-timing.mjs"], cwd=d, capture_output=True, text=True)
        with tempfile.TemporaryDirectory() as td:
            pngs = snap(d, mids, td)
            imgs[v] = [thumb(p, 520) for p in pngs]
            (fd / v).mkdir(parents=True, exist_ok=True)
            for l, p in zip(head, pngs):
                shutil.copy(p, fd / v / f"{l['n']:03d}.png")
        f = d / "STYLE.json"
        meta[v] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    b = header(proj, cfg, f"三版风格：{title}", "分镜 · 先选风格")
    b += (f'<div class="main">先在<b>三版表达风格</b>里选一版（也可以混搭，比如「B 的开头 + C 的配色」），再出完整分镜。'
          f'每版只做开头 {len(head)} 句、截自各自的真实 composition：开头最决定观众留不留，风格在开头就看得出，其余句子选定后再做。'
          f'直接说「选 B」就行。</div>')
    cols = f'style="grid-template-columns:repeat({len(variants)},1fr)"'
    b += f'<div class="st-g st-h" {cols}>'
    for v in variants:
        m = meta[v]
        b += (f'<div><div class="st-n"><span>{E(v)}</span>{E(m.get("name", "风格 " + v))}</div>'
              f'<div class="st-d">{E(m.get("desc", ""))}</div></div>')
    b += "</div>"
    for i, l in enumerate(head):
        b += (f'<div class="st-q"><span>第 {l["n"]} 句 · {l["t"]:.1f}–{l["end"]:.1f} s{"（估算）" if l["est"] else ""}</span>'
              f'{E(l["text"])}</div><div class="st-g" {cols}>')
        b += "".join(f'<div class="st-c"><img src="{imgs[v][i]}" alt="{E(v)} 第 {l["n"]} 句"></div>' for v in variants)
        b += "</div>"
    return write(proj, "styles", f"三版风格 · {title}", b)


# ---------------------------------------------------------------- ④ 试映报告
SECTIONS = ("一句话结论", "头 3 秒", "我在哪里会划走", "我没听懂的地方", "最有价值的 3 个瞬间", "画面问题", "给作者的 3 条最该改的建议")


def split_sections(text):
    """按 panel-output.md 里的小标题切；切不出来就整段原样显示。"""
    pat = re.compile(r"^\s*(?:#+\s*)?\**(" + "|".join(map(re.escape, SECTIONS)) + r"|行为预测|你这个身份还要额外回答)[^\n：:]*[：:]?\**\s*", re.M)
    ms = list(pat.finditer(text))
    if not ms:
        return [("", text.strip())]
    out = [("", text[:ms[0].start()].strip())] if text[:ms[0].start()].strip() else []
    for i, m in enumerate(ms):
        out.append((m.group(1), text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)].strip()))
    return out


def flagged(body):
    return {int(n) for n in re.findall(r"第\s*(\d+)\s*句", body)}


def panel(proj, a):
    f = proj / "pages/panel.json"
    if not f.exists():
        sys.exit(f"没有 {f}：先跑 vk viewer panel materials/timing.json [--video 成片]（要模型；见 references/10-观众模拟.md）")
    data = json.loads(f.read_text(encoding="utf-8"))
    cfg = load_series(proj)
    title = a.title or brief_field(proj, "主题") or proj.name
    lines, roles = data["lines"], data["roles"]
    marks = {}   # 句号 -> {"划走": [角色], "没听懂": [角色]}
    parsed = []
    for r in roles:
        secs = split_sections(r["output"])
        parsed.append((r, secs))
        for k, body in secs:
            kind = "划走" if k == "我在哪里会划走" else "没听懂" if k == "我没听懂的地方" else None
            if kind:
                for n in flagged(body):
                    marks.setdefault(n, {"划走": [], "没听懂": []})[kind].append(r["name"])
    b = header(proj, cfg, f"试映报告：{title}", "观众试映")
    b += (f'<div class="sub">{len(roles)} 个角色各看一遍、互相看不到对方的结论 · 看的是'
          f'{"逐句口播 + 每句一张画面" if data.get("with_frames") else "逐句口播（没给画面）"}'
          f'{" · 模型 " + E(data["model"]) if data.get("model") else ""}</div>')
    b += ('<div class="main">先看下面这张表：<b>被两个以上角色点名的句子</b>才值得先改；只有一个人提的先放着。'
          '各角色给的概率和打分只用来定位是哪一句，不是流量预测。</div>')
    b += '<h2>哪句被点名</h2><table class="heat"><tr><th>#</th><th>口播</th><th>想划走</th><th>没听懂</th></tr>'
    for l in lines:
        m = marks.get(l["n"], {"划走": [], "没听懂": []})
        k = len(set(m["划走"]) | set(m["没听懂"]))
        b += (f'<tr class="k{min(k, 2)}"><td>{l["n"]}</td><td>{E(l["text"])}</td>'
              f'<td>{E("、".join(dict.fromkeys(m["划走"])))}</td><td>{E("、".join(dict.fromkeys(m["没听懂"])))}</td></tr>')
    b += "</table><div class=\"roles\">"
    for r, secs in parsed:
        b += f'<div class="role"><h2>{E(r["name"])}</h2>'
        if r.get("persona"):
            b += f'<div class="persona">{E(r["persona"])}</div>'
        for k, body in secs:
            b += (f"<h3>{E(k)}</h3>" if k else "") + f"<pre>{E(body)}</pre>"
        b += "</div>"
    b += "</div>"
    return write(proj, "panel", f"试映报告 · {title}", b)

# ---------------------------------------------------------------- 工作台
VIDEO_EXT = (".mp4", ".mov")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")


def cover_page(proj, a=None):
    images, copy = artifacts.covers(proj), artifacts.caption(proj)
    if not (images or copy):
        return
    pre = "" if CAPTURE is not None else "../"
    body = "<h1>封面与发布文案</h1>"
    for pic in images:
        path = E(pre + pic.relative_to(proj).as_posix())
        body += (f'<figure style="display:inline-block;margin:0 16px 16px 0"><img src="{path}" '
                 f'style="max-width:100%;max-height:380px"><figcaption>{E(pic.name)}</figcaption></figure>')
    if copy:
        body += f'<pre style="white-space:pre-wrap">{E(copy.read_text(encoding="utf-8"))}</pre>'
    return write(proj, "cover", "封面 · " + proj.name, body)


def final_page(proj, a=None):
    outputs, drafts = artifacts.films(proj)
    if not outputs and not drafts:
        return
    pre = "" if CAPTURE is not None else "../"
    body = "<h1>渲染与交付</h1>"
    if not outputs:
        body += "<p>尚未发现最终成片，请核对母版，混音并验收。</p>"
    for clip in outputs + drafts:
        label = "成片文件" if clip in outputs else "其他渲染文件"
        src = E(pre + clip.relative_to(proj).as_posix())
        body += (f'<h2>{label} · {E(clip.name)}</h2><video src="{src}" controls preload="metadata" '
                 'style="max-height:65vh;max-width:100%"></video>')
    return write(proj, "final", "渲染 · " + proj.name, body)


VOICE_AF = ("highpass=f=80,equalizer=f=250:t=q:w=1:g=-2,equalizer=f=3500:t=q:w=1.2:g=6,"
            "equalizer=f=7000:t=q:w=1:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=80:makeup=2")


def workbench(proj, a=None):
    """工作台：见 workbench.py。概览、试映、成片三页用现成的页面函数收成 HTML 后嵌进去。"""
    global CAPTURE
    import workbench as wb
    cfg = load_series(proj)
    d, lines = load_lines(proj)
    title = (a and getattr(a, "title", None)) or brief_field(proj, "主题") or proj.name
    ns = argparse.Namespace(title=title, no_script=True)
    CAPTURE = {}
    try:
        for fn in (overview, panel, cover_page, final_page):
            try:
                fn(proj, ns)
            except SystemExit:
                pass                      # 还没到这一步（比如没有 panel.json）：对应 tab 灰着
        docs = dict(CAPTURE)
    finally:
        CAPTURE = None
    fd = proj / "pages/frames"
    frames = {l["n"]: thumb(fd / f"{l['n']:03d}.png", 420) for l in lines if (fd / f"{l['n']:03d}.png").exists()}
    sd = proj / "pages/frames-styles"
    styles_data = None
    if sd.exists():
        vs = sorted(x.name for x in sd.iterdir() if x.is_dir())
        imgs = {v: {int(f.stem): thumb(f, 420) for f in sorted((sd / v).glob("*.png"))} for v in vs}
        variants = []
        for v in vs:
            m = {}
            if (proj / "styles" / v / "STYLE.json").exists():
                m = json.loads((proj / "styles" / v / "STYLE.json").read_text(encoding="utf-8"))
            variants.append({"v": v, "name": m.get("name", f"风格 {v}"), "desc": m.get("desc", "")})
        rows_n = sorted({n for v in vs for n in imgs[v]})
        if variants and rows_n:
            styles_data = {"variants": variants, "rows": rows_n, "imgs": imgs}
    has_preview = (proj / "preview.html").exists()
    rows = [{"from": l["n"], "scene": l.get("scene", ""), "text": l["text"], "shot": l.get("shot", ""), "note": l.get("note", ""),
             "t": l["t"], "end": l["end"]} for l in lines]
    # 配音 tab：每句的配音文件、起止、和下一句的间隔、已设的调整（timing.json 每句的 "voice"）
    vrows, kk = [], {}
    for i, l in enumerate(lines):
        j = kk[l.get("scene")] = kk.get(l.get("scene"), -1) + 1
        key = f"{l.get('scene')}_{j}"
        f = proj / "assets/voice" / f"{key}.mp3"
        src = ""
        if f.exists():   # 试听用加过人声后期的版本，和出片（vk deliver）听到的一样；没有 ffmpeg 就退回原始配音
            fx = proj / "assets/voice_fx" / f"{key}.m4a"
            if not fx.exists() or fx.stat().st_mtime < f.stat().st_mtime:
                fx.parent.mkdir(exist_ok=True)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-af", VOICE_AF, "-c:a", "aac", "-b:a", "160k", str(fx)], capture_output=True)
            src = f"assets/voice_fx/{key}.m4a" if fx.exists() else f"assets/voice/{key}.mp3"
        nxt = lines[i + 1]["t"] if i + 1 < len(lines) else None
        vrows.append({"n": l["n"], "key": key, "src": src,
                      "t": l["t"], "end": l["end"], "gap": round(nxt - l["end"], 2) if nxt is not None else None,
                      "v": l.get("voice") or {}})
    films = sorted((proj / "deliver").glob("*.mp4"), key=lambda x: x.stat().st_mtime) if (proj / "deliver").exists() else []
    import script_desk as sdsk
    tabs = [
        {"k": "overview", "n": "收集素材", "ok": "overview" in docs, "c": "vk pages overview"},
        {"k": "text", "n": "写文案", "ok": bool(rows), "c": "vk pages script"},
        {"k": "styles", "n": "定风格", "ok": bool(styles_data), "c": "vk pages styles . --init A,B,C，分别设计，再用 --variants A,B,C 截图"},
        {"k": "sb", "n": "分镜", "ok": bool(frames), "c": "vk pages storyboard"},
        {"k": "mv", "n": "动效", "ok": has_preview, "c": "vk preview"},
        {"k": "cover", "n": "封面", "ok": "cover" in docs, "c": "将竖版和横版图片放到 cover/，发布文案写入上传版.md"},
        {"k": "final", "n": "渲染", "ok": "final" in docs, "c": "vk render，再 vk deliver"},
    ]
    latest = next((t["k"] for t in reversed(tabs) if t["ok"]), "text")
    data = {"title": title, "project": proj.name, "key": wb.make_key(proj, rows), "rows": rows,
            "scenes": [{"id": x["id"], "name": x.get("name", x["id"])} for x in d["scenes"] if x["id"] != "outro"],
            "frames": frames, "hasFrames": bool(frames), "styles": styles_data, "hasPreview": has_preview, "preview": "preview.html",
            "docs": {k: v for k, v in docs.items()}, "tabs": tabs, "latest": latest,
            "voice": vrows, "film": (str(films[-1].relative_to(proj)) if films else ""), "cps": sdsk.CPS, "edge": sdsk.EDGE, "comma": sdsk.COMMA, "pause": sdsk.PAUSE, "tail": sdsk.TAIL, "limit": 0}
    f = proj / "workbench.html"
    f.write_text(wb.build_page(data, title), encoding="utf-8")
    print(f"-> {f}（工作台：所有工序在这一页里切 tab）")
    return f


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["overview", "script", "storyboard", "styles", "panel", "cover", "workbench"])
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--title", help="页面标题；默认读 BRIEF.md 的「- 主题：」，再没有用项目名")
    ap.add_argument("--no-script", action="store_true", help="overview：不列逐句稿子（只定选题时用）")
    ap.add_argument("--video", help="storyboard：从这个成片取帧，而不是用 snapshot 截 composition")
    ap.add_argument("--max", type=int, default=10, help="storyboard：最多截几张（默认 10）")
    ap.add_argument("--all", action="store_true", help="storyboard：每句都截（整片动效做完后复查用）")
    ap.add_argument("--init", metavar="A,B,C", help="styles：把主项目复制成 styles/A、B、C 三份副本，然后各改各的风格")
    ap.add_argument("--variants", metavar="A,B,C", help="styles：出比较页的版本（默认 A,B,C，对应 styles/ 下的目录）")
    ap.add_argument("--frames", type=int, default=3, help="styles：每版截开头几句（默认 3）")
    ap.add_argument("--limit", type=float, help="script：时长上限（秒），超了总时长标红")
    ap.add_argument("--apply", metavar="文件", help="script：把文案台「复制给 Claude」的内容写回 timing.json（- 读标准输入）")
    a = ap.parse_args()
    proj = find_project(a.project, need_index=a.kind == "storyboard" and not a.video or (a.kind == "styles" and bool(a.init)))
    if not proj:
        sys.exit(f"{a.project} 不是画面项目（要有 materials/timing.json；分镜页还要 index.html）")
    if a.kind == "script":
        import script_desk
        if a.apply:
            return script_desk.apply(proj, a.apply)
        script_desk.build(proj, a, load_lines, load_series, brief_field)
    elif a.kind == "styles" and a.init:
        return styles_init(proj, [v.strip() for v in a.init.split(",") if v.strip()])
    else:
        {"overview": overview, "storyboard": storyboard, "styles": styles, "panel": panel, "cover": cover_page, "workbench": workbench}[a.kind](proj, a)
    if a.kind != "workbench":
        workbench(proj, a)        # 出完任何一页都顺手刷新工作台


if __name__ == "__main__":
    main()
