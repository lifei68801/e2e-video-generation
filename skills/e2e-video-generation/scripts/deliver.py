#!/usr/bin/env python3
"""出片：有人声的成片 → 配乐 + 响度归一 → 成片（画面流不重新编码）。

    vk deliver <有人声的成片.mp4> [-o 输出目录] [--name 片名] [--bgm 配乐.mp3|none] [--drop 15] [--lufs -16] [--skip-gate]

画面从哪来都行，只要视频里已经有配音音轨（vk render 的产物就是）。
- 开跑前先过一致性闸门（vk status：文案、配音都是最新，输入的成片比动效 / 配音 / 时间轴都新），--skip-sync-check 跳过；
- 再过 gate（第 0 秒开口、开头不自我介绍、第一帧非空、片尾、系列包没被改、L2 rubric）；有 ✗ 就停。--skip-gate 跳过。
  L2 要求 materials/rubric.json 存在且 strict 通过；确实没有就加 --skip-rubric。
- 再按配音合格线验收（vk voice-qa：嘴上语速、每句快慢、小顿、句末 / 句内停顿）；有 ✗ 就停。--skip-voice-qa 跳过
  （只给画面卡死时间、没法按配音排停顿的片子用）。
- 配乐：--bgm 指定，或 series.json 的 bgm，或环境变量 EVG_BGM；都没有就不配乐（本仓库不带配乐文件，请用你有授权的）。
  配乐不够长就循环主体段，末尾淡出；人声处自动压低到约 0.12。--drop 秒数：配乐里有「重拍」时，
  在约这个秒数附近找能量突增处，把它对齐到成片 0.3 秒；没有就不传，配乐从头放。
- 响度：两遍 loudnorm（先测、再用测得值线性归一）到 series.json 的 lufs（默认 −16，06 A38：约 −16 ±1），真峰值 −1.2 dBTP，48 kHz 立体声 AAC 192k。
- 出片后自动跑 vk qa --final，报响度、开头 10 秒有没有配乐，列出提醒和不通过项。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio  # noqa: E402
import voice_qa  # noqa: E402
import gate  # noqa: E402
import qa  # noqa: E402
from common import find_project, load_env, load_series, probe, read_audio, run  # noqa: E402


def loudnorm_filter(src, lufs, tp=-1.2, lra=9):
    """两遍 loudnorm：第一遍测，第二遍带测得值做线性归一。"""
    base = f"loudnorm=I={lufs}:TP={tp}:LRA={lra}"
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", src, "-af", base + ":print_format=json", "-f", "null", "-"]).stderr
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", err, re.S)
    if not m:
        return base
    j = json.loads(m.group(0))
    try:
        return (f"{base}:measured_I={j['input_i']}:measured_TP={j['input_tp']}:measured_LRA={j['input_lra']}"
                f":measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true")
    except KeyError:
        return base


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="有人声的成片（没有配乐）")
    ap.add_argument("-o", "--outdir", help="输出目录（默认和输入同目录）")
    ap.add_argument("--name", help="片名（默认输入文件名 + _final）")
    ap.add_argument("--bgm", help="配乐文件；none = 不加")
    ap.add_argument("--drop", type=float, help="配乐重拍大约在第几秒（有重拍才传）")
    ap.add_argument("--lufs", type=float, help="目标响度，默认取 series.json（−16）")
    ap.add_argument("--project")
    ap.add_argument("--skip-gate", action="store_true")
    ap.add_argument("--skip-rubric", action="store_true", help="跳过 L2 materials/rubric.json 闸门（不建议）")
    ap.add_argument("--skip-sync-check", action="store_true", help="跳过一致性闸门（文案、配音最新，成片比上游新）")
    ap.add_argument("--skip-voice-qa", action="store_true", help="跳过配音合格线验收")
    ap.add_argument("--duration", help="时长区间（vk qa 用），如 10-600")
    a = ap.parse_args()
    load_env()
    src = Path(a.src).resolve()
    if not src.exists():
        sys.exit(f"没有 {src}")
    proj = Path(a.project).resolve() if a.project else find_project(src.parent)
    cfg = load_series(proj)
    if proj and not a.skip_sync_check:
        import sync
        bad = sync.gate(proj, src)
        if bad:
            sys.exit("✗ 一致性没过，这条成片可能是旧的（vk status 看详情；确实要出就加 --skip-sync-check）：\n  " + "\n  ".join(bad))
        print("✓ 一致性：文案、配音、成片都是最新")
    if not a.skip_gate:
        rep = gate.check(src, proj, require_rubric=not a.skip_rubric)
        rep.show(only_problems=True)
        if rep.bad:
            sys.exit("交片检查没过，先改好再出片（vk check video / 或 --skip-gate）")
        print("✓ 交片检查通过")
    if not a.skip_voice_qa and proj and (proj / "materials/timing.json").exists():
        ok, rows = voice_qa.report(voice_qa.measure(src, json.loads((proj / "materials/timing.json").read_text(encoding="utf-8"))), cfg.get("voice_qa"))
        print("配音合格线：\n" + "\n".join("  " + r for r in rows))
        if not ok:
            sys.exit("配音没过合格线：按 ✗ 改（vk voice 重配 / 改稿 / series.json 的 voice 参数），确实不适用加 --skip-voice-qa")
    outdir = Path(a.outdir).resolve() if a.outdir else src.parent
    outdir.mkdir(parents=True, exist_ok=True)
    name = a.name or src.stem + "_final"
    out = outdir / f"{name}.mp4"
    bgm = a.bgm if a.bgm is not None else (os.environ.get("EVG_BGM") or cfg.get("bgm") or "")
    if bgm in ("", "none"):
        bgm = None
    elif proj and not Path(bgm).is_absolute() and (proj / bgm).exists():
        bgm = str(proj / bgm)
    if bgm and not Path(bgm).exists():
        sys.exit(f"找不到配乐 {bgm}")
    lufs = a.lufs if a.lufs is not None else cfg["lufs"]

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vn", "-ac", "1", "-ar", str(audio.SR), tmp / "voice.wav"], check=True)
        voice = read_audio(tmp / "voice.wav", audio.SR)
        if not np.any(np.abs(voice) > 0.01):
            sys.exit("✗ 输入里没有人声：deliver 要的是配好音的成片")
        music, voice = audio.mix_bgm(tmp / "voice.wav", bgm, tmp / "mix.wav", a.drop)
        head = None
        if bgm:
            head = 20 * np.log10(np.sqrt(np.mean(music[:10 * audio.SR] ** 2)) + 1e-9)
        flt = loudnorm_filter(tmp / "mix.wav", lufs)
        r = run(["ffmpeg", "-v", "error", "-y", "-i", src, "-i", tmp / "mix.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                 "-af", flt, "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out])
        if r.returncode:
            sys.exit(f"封装失败：{r.stderr[-600:]}")

    I = audio.measure(out)
    print(f"配乐：{'无（没有指定配乐文件）' if not bgm else Path(bgm).name}" + (f"；开头 10 秒配乐 {head:.1f} dB {'✓' if head > -45 else '✗ 听不到'}" if bgm else ""))
    if I:
        print(f"响度：I {I[0]:.1f} LUFS（目标 {lufs:g}）· LRA {I[1]:.1f} · 真峰值 {I[2]:.1f} dBTP")
    dur = tuple(float(x) for x in a.duration.split("-")) if a.duration else None
    rep = qa.qa(out, proj, final=True, dur=dur)
    rep.show(only_problems=True)
    print(f"-> {out}")
    sys.exit(1 if rep.bad or (bgm and head is not None and head <= -45) else 0)


if __name__ == "__main__":
    main()
