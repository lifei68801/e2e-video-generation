#!/usr/bin/env python3
"""观众模拟（可选，要调模型）：让零背景的模型扮演刷到这条视频的观众，只按 SKILL.md 里的四条原则挑问题。
用法和注意事项见 references/10-观众模拟.md。

    vk viewer script  materials/timing.json            # 稿子：先答「前 5 秒」题，再逐条过四条原则
    vk viewer opening 成片.mp4 [--timing …]             # 开头：截 0/1/2/3/5 秒的画面配字幕，只问开头（要看图的模型）
    vk viewer frames  --video 成片.mp4 --timing …       # 整片：每句取一张图，每张标「第 N 句」+ 字幕（也可直接给 png，见 -h）
    vk viewer panel   materials/timing.json [--video …] # 多角色：每个角色单独调一次，互不看对方结论
    （等价：python3 scripts/viewer_check.py <子命令> …；vk check opening 也会顺带跑 opening）

所有子命令都支持：
    --codex         使用已登录的 Codex CLI 和 GPT-6.3 Astra 试映（实际调用消耗账户额度）
    --dry-run       只打印将发送的提示词（图片只列文件名），不调 API、不要 key
    --persona 文字   目标观众一句话描述；不给就读 series.json 的 viewer_persona，再没有用通用默认

series.json 里可选的键：viewer_persona（一句话观众画像）、viewer_domain（所讲领域，默认「这个领域」）、
viewer_platform（默认「短视频平台」）、viewer_roles（panel 的角色列表，格式见 templates/viewer/roles.example.json）。

环境变量（OpenAI 兼容端点，见 .env.example）：
    OPENAI_BASE_URL   默认 https://api.openai.com/v1
    OPENAI_API_KEY    必填；没有就整个跳过，退出码 0（这一步是可选的）
    EVG_MODEL         模型名，必填（有图的子命令要支持图片输入）

- 四条原则只从 SKILL.md 的 PRINCIPLES 标记里读，这里不另写一份；开头那题原文引用其中「开头锋利」一条。
- 模型的话只用来找「哪里划走、哪里没听懂」，不当成通过 / 不通过的依据，更不是流量预测；不要把单次意见写成规则。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SKILL, find_project, load_env, load_series  # noqa: E402

TPL = SKILL / "templates/viewer"
DEFAULT_PERSONA = "对这个领域好奇、听得懂日常叙事但不熟悉专业术语的成年人"
DEFAULT_PLATFORM = "短视频平台"
DEFAULT_DOMAIN = "这个领域"
CPS = 4.5   # 没有配音时按字数估时长：每秒约 4.5 个字（只是估计，配音后用真实时间）
OPENING_SECS = (0, 1, 2, 3, 5)


def tpl(name, **kw):
    s = (TPL / name).read_text(encoding="utf-8").strip("\n")
    for k, v in kw.items():
        s = s.replace("{{" + k + "}}", str(v))
    return s


def principles():
    """只取编号的四条原则；观众画像由 persona 配置，不从这里读。"""
    m = re.search(r"<!-- PRINCIPLES:BEGIN -->(.*?)<!-- PRINCIPLES:END -->", (SKILL / "SKILL.md").read_text(encoding="utf-8"), re.S)
    if not m:
        sys.exit("SKILL.md 里没有 PRINCIPLES 标记")
    return "\n".join(l for l in m.group(1).splitlines() if re.match(r"\d+\. ", l.strip()))


def opening_rule():
    m = re.search(r"^1\. \*\*开头锋利\*\*.*$", principles(), re.M)
    if not m:
        sys.exit("SKILL.md 的 PRINCIPLES 里没找到「1. **开头锋利**」那一条")
    return m.group(0)


# ---------------------------------------------------------------- 配置
class Cfg:
    def __init__(self, a, anchor):
        proj = find_project(anchor)
        s = load_series(proj) if proj else {}
        self.persona = a.persona or s.get("viewer_persona") or DEFAULT_PERSONA
        self.domain = s.get("viewer_domain") or DEFAULT_DOMAIN
        self.platform = s.get("viewer_platform") or DEFAULT_PLATFORM
        self.series_roles = s.get("viewer_roles")
        self.proj = proj

    def viewer(self):
        return f"你是在{self.platform}刷到这条竖屏讲解视频的观众：{self.persona}。你没有任何背景资料，只看到下面的内容。"


def parse_roles(a, cfg):
    if getattr(a, "roles", None):
        roles = json.loads(Path(a.roles).read_text(encoding="utf-8"))
    elif cfg.series_roles:
        roles = cfg.series_roles
    else:
        roles = json.loads((TPL / "roles.example.json").read_text(encoding="utf-8"))
    for spec in getattr(a, "add_role", None) or []:
        name, _, persona = spec.partition("=")
        if not persona:
            sys.exit(f"--add-role 要写成 名字=一句话描述，收到：{spec}")
        roles.append({"name": name.strip(), "persona": persona.strip(), "extra": ""})
    if getattr(a, "only", None):
        roles = [r for r in roles if r["name"] in a.only]
    if not roles:
        sys.exit("没有可用的角色")
    return roles


# ---------------------------------------------------------------- 稿子
def load_lines(timing):
    """[{n, t, end, text, est}]：去掉片尾卡；n 是句号（从 1 起），所有子命令共用这个编号。
    没有 t/end（还没配音）时按字数估：est=True。"""
    d = json.loads(Path(timing).read_text(encoding="utf-8"))
    out, cur = [], 0.0
    for l in (x for x in d["lines"] if x.get("scene") != "outro"):
        est = "t" not in l or "end" not in l
        if est:
            t = cur
            end = t + max(1.0, sum(1 for c in l["text"] if not c.isspace() and not re.match(r"[，。！？、；：,.!?;:]", c)) / CPS)
            cur = end
        else:
            t, end = float(l["t"]), float(l["end"])
        out.append({"n": len(out) + 1, "t": t, "end": end, "text": l["text"], "est": est})
    return out


def line_str(l):
    return f"{l['n']}. [{l['t']:.1f}–{l['end']:.1f} 秒{'，估算' if l['est'] else ''}] {l['text']}"


def script_block(lines):
    s = "\n".join(line_str(l) for l in lines)
    if any(l["est"] for l in lines):
        s += f"\n（标「估算」的时间是按每秒约 {CPS} 字估的，还没配音，只作参考。）"
    return s


def caption_at(lines, sec):
    return next((l for l in lines if l["t"] <= sec < l["end"] + 0.25), None)


# ---------------------------------------------------------------- 模型
class Img:
    def __init__(self, path, label=""):
        self.path, self.label = str(path), label


def to_api(parts):
    if isinstance(parts, str):
        return parts
    out = []
    for p in parts:
        if isinstance(p, Img):
            b = base64.b64encode(Path(p.path).read_bytes()).decode()
            out.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + b}})
        else:
            out.append({"type": "text", "text": p})
    return out


def show(parts):
    if isinstance(parts, str):
        return parts
    return "\n".join(f"[图片：{p.path}]" if isinstance(p, Img) else p for p in parts)


USE_CODEX = False


def ask(system, parts, dry, title=""):
    if USE_CODEX:
        from codex_viewer import MODEL, review
        chunks = [parts] if isinstance(parts, str) else parts
        images, prompt = [], []
        for chunk in chunks:
            if isinstance(chunk, Img):
                images.append(chunk.path)
                prompt.append(f"[图 {len(images)}]")
            else:
                prompt.append(chunk)
        print(f"Codex · {MODEL} · {len(images)} 张图" + (" · 仅预览" if dry else ""), file=sys.stderr)
        if not dry:
            try:
                return review(system, "\n".join(prompt), images)
            except RuntimeError as exc:
                sys.exit(str(exc))
    if dry:
        print(f"===== {title or '将发送的提示词'}（干跑，未调 API）=====\n--- system ---\n{system}\n--- user ---\n{show(parts)}\n")
        return None
    key, model = os.environ.get("OPENAI_API_KEY"), os.environ.get("EVG_MODEL")
    if not key or not model:
        print("未设置 OPENAI_API_KEY / EVG_MODEL：跳过观众模拟（可选步骤，见 .env.example；--dry-run 可只看提示词）")
        sys.exit(0)
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": to_api(parts)}]}
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001
        sys.exit(f"调用模型失败：{e}")


# ---------------------------------------------------------------- 取图
def grab(video, secs, outdir, dry):
    """按秒截帧，返回路径列表。干跑只给占位文件名，不调 ffmpeg。"""
    paths = []
    for i, t in enumerate(secs):
        f = Path(outdir) / f"f{i:03d}_{t:.1f}s.png"
        if not dry:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", str(f)], check=True)
        paths.append(f)
    return paths


def frame_parts(lines, pngs, nums, ref):
    """每张图前面标「第 N 句」+ 那一刻的字幕：静帧最容易让模型数错句号，所以每张都标。"""
    by_n = {l["n"]: l for l in lines}
    parts = []
    for png, n in zip(pngs, nums):
        l = by_n.get(n)
        cap = f"（约 {l['t']:.1f} 秒）字幕：{l['text']}" if l else ""
        parts += [f"第 {n} 句 {cap}", Img(png)]
    if ref:
        parts.append(f"下面 {len(ref)} 张是同系列上一集的截图，只用来回答附加题（和这一集像不像同一个系列：只比颜色、字体、气质，不比版式和内容）：")
        parts += [Img(r) for r in ref]
    return parts


EXTRA_FRAMES = ("另外：同一句字幕下如果有好几张截图几乎一样，而这句讲的是一个过程（谁从哪动到哪），指出来——讲过程的画面不该长时间静止。"
                "画面是静帧，你看不到动效：不要想当然地描述它怎么动，只说你能看到的；左右、上下方位以图上文字和箭头为准，拿不准就说拿不准。")


# ---------------------------------------------------------------- 子命令
def cmd_script(a):
    cfg = Cfg(a, Path(a.timing).resolve().parent)
    lines = load_lines(a.timing)
    txt = (f"下面是这条视频的逐句口播（方括号里是起止时间）：\n{script_block(lines)}\n\n"
           f"{tpl('opening-question.md', opening_rule=opening_rule())}\n\n{tpl('checks.md', principles=principles(), unit='第几句')}")
    return [(None, ask(cfg.viewer(), txt, a.dry_run, "script"))]


def cmd_opening(a):
    anchor = Path(a.timing).resolve().parent if a.timing else Path(a.video).resolve().parent
    cfg = Cfg(a, anchor)
    tp = Path(a.timing) if a.timing else (cfg.proj / "materials/timing.json" if cfg.proj else None)
    lines = load_lines(tp) if tp and tp.exists() else []
    parts = [f"下面是这条视频开头 {'、'.join(map(str, OPENING_SECS))} 秒的画面，每张配那一刻的字幕。只判断开头，唯一标准是这一条：\n{opening_rule()}\n"
             "回答：第一个画面立住了什么问题？到第 5 秒你知道这条视频要讲什么吗？会不会划走？具体差在哪？不给画面或写法上的具体规定。"]
    with tempfile.TemporaryDirectory() as td:
        pngs = grab(a.video, OPENING_SECS, td, a.dry_run)
        for t, f in zip(OPENING_SECS, pngs):
            l = caption_at(lines, t)
            parts += [f"第 {t} 秒，口播：{l['text'] if l else '（此刻没有口播）'}", Img(f)]
        return [(None, ask(cfg.viewer(), parts, a.dry_run, "opening"))]


def pick_frames(a, lines, td):
    """返回 (pngs, 句号列表)。三种来源：--video 每句取中点；--png + --nums；--png + --captions 退化为按顺序编号。"""
    if a.video:
        sel = [l for l in lines if not a.nums or l["n"] in a.nums]
        mids = [(l["t"] + l["end"]) / 2 for l in sel]
        return grab(a.video, mids, td, a.dry_run), [l["n"] for l in sel]
    if not a.pngs:
        sys.exit("要给 --video 成片，或直接给 png 截图")
    stems = [Path(p).stem for p in a.pngs]
    by_name = [int(s) for s in stems] if all(s.isdigit() for s in stems) else None   # pages/frames/NNN.png 的文件名就是句号
    nums = a.nums or by_name or list(range(1, len(a.pngs) + 1))
    if len(nums) != len(a.pngs):
        sys.exit(f"--nums 有 {len(nums)} 个，截图有 {len(a.pngs)} 张，要一一对应")
    return a.pngs, nums


def cmd_frames(a):
    cfg = Cfg(a, Path(a.timing).resolve().parent)
    lines = load_lines(a.timing)
    with tempfile.TemporaryDirectory() as td:
        pngs, nums = pick_frames(a, lines, td)
        head = (f"下面是这条视频按时间顺序的 {len(pngs)} 张画面，每张图前面标了它对应的句号和字幕；请用图前标的句号，不要自己数。"
                f"完整口播：\n{script_block(lines)}\n\n{tpl('checks.md', principles=principles(), unit='第几句（用图前标的句号）')}\n\n{EXTRA_FRAMES}")
        parts = [head] + frame_parts(lines, pngs, nums, a.ref)
        return [(None, ask(cfg.viewer(), parts, a.dry_run, "frames"))]


def cmd_panel(a):
    cfg = Cfg(a, Path(a.timing).resolve().parent)
    lines = load_lines(a.timing)
    roles = parse_roles(a, cfg)
    outs = []
    with tempfile.TemporaryDirectory() as td:
        pngs, nums = pick_frames(a, lines, td) if (a.video or a.pngs) else ([], [])
        for r in roles:   # 每个角色一次独立调用：看不到别的角色，也看不到别的角色的结论
            sub = lambda s: s.replace("{{domain}}", cfg.domain)  # noqa: E731
            system = (f"{tpl('scene.md', platform=cfg.platform)}\n\n你的身份：{sub(r['persona'])}\n你没有任何背景资料，只看到下面的内容。")
            predict = "" if a.no_predict else tpl("predict.md")
            head = (f"下面是这条视频的逐句口播（方括号里是起止时间）：\n{script_block(lines)}\n\n"
                    f"{tpl('opening-question.md', opening_rule=opening_rule())}\n\n"
                    f"{tpl('panel-output.md', predict=predict)}")
            if r.get("extra"):
                head += f"\n\n你这个身份还要额外回答：\n{sub(r['extra'])}"
            if pngs:
                head += f"\n\n{EXTRA_FRAMES}\n每张图前标了句号，请用它。"
                parts = [head] + frame_parts(lines, pngs, nums, [])
            else:
                parts = head
            o = ask(system, parts, a.dry_run, f"panel 角色：{r['name']}")
            outs.append((r["name"], o))
    return outs


def save_panel(a, outs):
    """把各角色的原话存到 <项目>/pages/panel.json，vk pages panel 拿它出试映报告页。"""
    proj = find_project(Path(a.timing).resolve().parent, need_index=False)
    if not proj or not any(o for _, o in outs):
        return
    cfg = Cfg(a, proj)
    roles = {r["name"]: r for r in parse_roles(a, cfg)}
    data = {"model": os.environ.get("EVG_MODEL", ""), "with_frames": bool(a.video or a.pngs),
            "lines": [{k: l[k] for k in ("n", "t", "end", "text", "est")} for l in load_lines(a.timing)],
            "roles": [{"name": n, "persona": roles.get(n, {}).get("persona", "").replace("{{domain}}", cfg.domain), "output": o}
                      for n, o in outs if o]}
    f = proj / "pages/panel.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"\n已存 {f}；vk pages panel 出试映报告页")


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--codex", action="store_true", help="用已登录的 Codex CLI 调 GPT-6.3 Astra，消耗账户额度。可配合 --dry-run")
    common.add_argument("--dry-run", action="store_true", help="只打印将发送的提示词，不调 API")
    common.add_argument("--persona", help="目标观众一句话描述（覆盖 series.json 的 viewer_persona）")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("script", parents=[common]); p.add_argument("timing"); p.set_defaults(f=cmd_script)
    p = sp.add_parser("opening", parents=[common]); p.add_argument("video"); p.add_argument("--timing"); p.set_defaults(f=cmd_opening)
    for name, f in (("frames", cmd_frames), ("panel", cmd_panel)):
        p = sp.add_parser(name, parents=[common])
        if name == "panel":
            p.add_argument("timing", help="materials/timing.json")
        else:
            p.add_argument("--timing", required=True, help="materials/timing.json")
        p.add_argument("--video", help="成片：每句取中点一帧")
        p.add_argument("--png", dest="pngs", action="extend", nargs="+", default=[], help="直接给截图，可给多张或重复；配 --nums 指明各是第几句")
        p.add_argument("--nums", type=lambda s: [int(x) for x in s.split(",")], help="句号列表，如 1,2,5；配 --video 时只取这几句")
        p.set_defaults(f=f)
        if name == "frames":
            p.add_argument("--ref", nargs="*", default=[], help="同系列上一集的截图，多答一题：像不像同一个系列")
        else:
            p.add_argument("--roles", help="角色 json（格式见 templates/viewer/roles.example.json）")
            p.add_argument("--add-role", action="append", help="再加一个角色：名字=一句话描述（可重复）")
            p.add_argument("--only", nargs="*", help="只跑这几个角色（按名字）")
            p.add_argument("--no-predict", action="store_true", help="不要行为预测那一段")
    a = ap.parse_args()
    global USE_CODEX
    USE_CODEX = a.codex
    if not USE_CODEX:
        load_env()
    outs = a.f(a)
    for name, out in outs:
        if out:
            print(f"\n===== {name} =====\n{out}" if name else out)
    if a.cmd == "panel" and not a.dry_run:
        save_panel(a, outs)
        print("\n提醒：各角色的概率和评价只用来定位「哪句划走、哪句没听懂」，不是流量预测，也别写成规则。")


if __name__ == "__main__":
    main()
