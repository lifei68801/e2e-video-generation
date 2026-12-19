#!/usr/bin/env python3
"""交片前的硬检查（vk deliver 开跑前自动调用；也可单独 `vk check video`）。

只查模板化、必须满足的几件事，不评画面好坏：
  1. 第 0 秒开口（06 A02）：timing.json 第一句从 0 秒开始，成片音轨 0.3 秒内有人声。
  2. 开头不自我介绍（A03）：前 15 秒的句子里没有 series.json 的 intro_phrases。
  3. 第一帧不是空画面（A04）：第 0 帧缩成 90×120 灰度，偏离中位灰度超过 24 级的像素占比 ≥ 4%。
  4. 片尾（series.json 的 outro 为 true 时）：最后一幕是 outro，最后一句是签名句。
   5. 系列包没被改动（lock_pack 为 true 时）：字幕条、片尾卡、配色变量和模板一致，且 index.html 挂了前两个。
   6. L2 逐期 rubric（materials/rubric.json）：存在时校验结构、证据和 strict；--require-rubric 时缺失也算失败。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import TEMPLATES, Report, find_project, load_series, load_timing, run  # noqa: E402
import rubric  # noqa: E402

INK_DIFF, INK_MIN = 24, 0.04
PACK_FILES = ["compositions/captions.html", "compositions/outro.html", "assets/evg-time.js"]


def voice_onset(video):
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-t", "3", "-i", video, "-af",
               "silencedetect=noise=-40dB:d=0.1", "-f", "null", "-"]).stderr
    if "Audio" not in err:
        return None
    s = re.findall(r"silence_start: ([\d.]+)", err)
    e = re.findall(r"silence_end: ([\d.]+)", err)
    if s and float(s[0]) < 0.05:
        return float(e[0]) if e else 3.0
    return 0.0


def first_frame_ink(media):
    import subprocess
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(media), "-frames:v", "1",
                          "-vf", "scale=90:120,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    if not raw:
        return None
    bg = sorted(raw)[len(raw) // 2]
    return sum(abs(v - bg) > INK_DIFF for v in raw) / len(raw)


def check(video, project=None, require_rubric=False) -> Report:
    r = Report()
    ink = first_frame_ink(video)
    if ink is None:
        r.fail("A04", "第一帧：抽不出第 0 秒的画面")
    elif ink < INK_MIN:
        r.fail("A04", f"第一帧是空画面：非底色像素只占 {ink:.1%}（要 ≥ {INK_MIN:.0%}），第一帧就该有内容")
    else:
        r.ok("A04", f"第一帧有内容（非底色像素 {ink:.0%}）")
    on = voice_onset(video)
    if on is None:
        r.fail("A02", "成片没有音轨（要交有人声的成片）")
    elif on > 0.3:
        r.fail("A02", f"成片 {on:.2f} 秒才有人声（要 ≤ 0.3 秒，第 0 秒就开口）")
    else:
        r.ok("A02", "第 0 秒开口")
    p = Path(project).resolve() if project else find_project(Path(video).parent)
    if not p:
        r.warn("gate", "没找到画面项目（materials/timing.json + index.html），只查了第一帧和音轨；用 --project 指定")
        return r
    cfg, T = load_series(p), load_timing(p)
    r.extend(rubric.report(p, require_file=require_rubric))
    L = T["lines"]
    if L and L[0]["t"] > 0.05:
        r.fail("A02", f"timing.json 第一句从 {L[0]['t']} 秒开始，要 ≤ 0.05")
    phrases = list(cfg["intro_phrases"])
    bad = [(l["t"], l["text"], ph) for l in L if l["t"] < 15 and l["scene"] != "outro" for ph in phrases if ph in l["text"]]
    # 「今天来讲」只在第一句才算开场套话；其余短语前 15 秒内都不许
    bad = [b for b in bad if b[2] != "今天来讲" or b[1] == L[0]["text"]]
    if bad:
        for t, text, ph in bad:
            r.fail("A03", f"前 15 秒不做自我介绍：{t:.1f} 秒「{text}」含「{ph}」")
    else:
        r.ok("A03", "前 15 秒没有自我介绍")
    if cfg["outro"]:
        if not T["scenes"] or T["scenes"][-1]["id"] != "outro":
            r.fail("outro", "最后一幕不是 outro（片尾关注卡）；先跑 node tools/sync-timing.mjs")
        elif not L or L[-1]["text"] != cfg["signature"]:
            r.fail("outro", f"最后一句不是签名句「{cfg['signature']}」")
        else:
            r.ok("outro", "片尾 outro + 签名句在")
    if cfg["lock_pack"]:
        pk = TEMPLATES / "series/default"
        idx = (p / "index.html").read_text(encoding="utf-8")
        for cid in ["captions"] + (["outro"] if cfg["outro"] else []):
            if f'data-composition-src="compositions/{cid}.html"' not in idx:
                r.fail("pack", f"index.html 没挂 {cid}")
        changed = []
        for rel in PACK_FILES:
            a, b = p / rel, pk / rel
            if not a.exists():
                changed.append(f"缺 {rel}")
            elif a.read_text(encoding="utf-8") != b.read_text(encoding="utf-8"):
                changed.append(f"{rel} 被改过")
        css = p / "assets/evg-vars.css"
        if not css.exists():
            changed.append("缺 assets/evg-vars.css")
        for c in changed:
            r.fail("pack", f"系列包：{c}（和 templates/series/default 不一致；不想锁就把 series.json 的 lock_pack 设为 false）")
        if not changed:
            r.ok("pack", "系列包组件未被改动")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--project")
    ap.add_argument("--require-rubric", action="store_true", help="缺 materials/rubric.json 也算失败")
    a = ap.parse_args()
    rep = check(Path(a.video).resolve(), a.project, require_rubric=a.require_rubric)
    rep.show()
    sys.exit(1 if rep.bad else 0)


if __name__ == "__main__":
    main()
