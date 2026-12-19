#!/usr/bin/env python3
"""成片自查：找出不该留给观众（也不该留给审片人）去发现的明显问题。只看画面本身，不调模型。

  黑屏（A40）  整帧什么都没有，持续 ≥ --blank 秒
  空屏（A06）  内容区非底色像素 < 4.5%，持续 ≥ --blank 秒（默认 1 秒）
  不动（A12）  内容区灰度均值帧差 < 0.15，持续 ≥ --freeze 秒（默认 4 秒报错；vk qa 另给 3 秒起的提醒）
  字多（A07）  同屏汉字 ≥ --chars 个且持续 ≥ 2 秒。要 OCR：macOS 装 `pip install ocrmac`；没装就跳过这一项

内容区用 series.json 的 content_crop（占画面比例），或 --crop x0,y0,x1,y1（比例）。有问题退出码 1。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Report, fmt_t, find_project, gray_frames, load_series, probe  # noqa: E402

FPS = 4
W, H = 120, 160


def runs(mask, min_len):
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if i - start >= min_len:
                out.append((start, i))
            start = None
    return out


def crop_filter(pr, frac):
    x0, y0, x1, y1 = frac
    w, h = pr["w"], pr["h"]
    return f"crop={int((x1 - x0) * w) // 2 * 2}:{int((y1 - y0) * h) // 2 * 2}:{int(x0 * w)}:{int(y0 * h)}"


def analyze(video, crop_frac, freeze=4.0, blank=1.0, skip=()):
    """返回 dict：black / blank / still 三组区间（秒）。"""
    pr = probe(video)
    full = gray_frames(video, W, H, FPS)
    body = gray_frames(video, W, H, FPS, vf_pre=crop_filter(pr, crop_frac))
    n = min(len(full), len(body))
    full, body = full[:n], body[:n]
    black = (full.mean(axis=(1, 2)) < 16) & (full.std(axis=(1, 2)) < 3)
    med = np.median(body.reshape(n, -1), axis=1)[:, None, None]
    blk = ((np.abs(body - med) > 25).mean(axis=(1, 2)) < 0.045) & ~black
    diff = np.r_[np.inf, np.abs(np.diff(body, axis=0)).mean(axis=(1, 2))]
    still = diff < 0.15
    for s0, e0 in skip:                      # 固定组件（如片尾关注卡）画面本来就稀疏，不查空屏
        blk[int(s0 * FPS):int(e0 * FPS) + 1] = False
    f = lambda mask, sec: [(s / FPS, e / FPS) for s, e in runs(mask, max(1, round(sec * FPS)))]
    return {"seconds": n / FPS, "black": f(black, blank), "blank": f(blk, blank), "still": f(still, freeze)}


def text_heavy(video, crop_frac, limit=40):
    try:
        from ocrmac import ocrmac
    except ImportError:
        return None
    pr = probe(video)
    tmp = Path(tempfile.mkdtemp(prefix="evg_ocr_"))
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"{crop_filter(pr, crop_frac)},fps=1", str(tmp / "%05d.png")], check=True)
    counts = []
    for f in sorted(tmp.glob("*.png")):
        text = "".join(t for t, _, _ in ocrmac.OCR(str(f), language_preference=["zh-Hans", "en-US"]).recognize())
        counts.append(len(re.findall(r"[一-鿿]", text)))
        f.unlink()
    tmp.rmdir()
    return [(s, e, max(counts[s:e])) for s, e in runs([c >= limit for c in counts], 2)]


def report(video, crop_frac, freeze=4.0, blank=1.0, chars=40, ocr=True, still=True, skip=()) -> Report:
    r = Report()
    a = analyze(video, crop_frac, freeze, blank, skip)
    for code, key, name in (("A40", "black", "黑屏"), ("A06", "blank", "空屏")):
        if a[key]:
            for s, e in a[key]:
                r.fail(code, f"{name} {fmt_t(s)}–{fmt_t(e)}（{e - s:.1f} 秒）")
        else:
            r.ok(code, f"没有超过 {blank:g} 秒的{name}")
    if still:
        if a["still"]:
            for s, e in a["still"]:
                r.fail("A12", f"画面不动 {fmt_t(s)}–{fmt_t(e)}（{e - s:.1f} 秒）：口播在继续、画面却停着")
        else:
            r.ok("A12", f"没有超过 {freeze:g} 秒不动的画面")
    if ocr:
        th = text_heavy(video, crop_frac, chars)
        if th is None:
            r.warn("A07", "没装 ocrmac（仅 macOS），跳过字多检查")
        elif th:
            for s, e, peak in th:
                r.fail("A07", f"字多 {fmt_t(s)}–{fmt_t(e)}，同屏最多 {peak} 个汉字")
        else:
            r.ok("A07", f"同屏汉字没有长时间超过 {chars} 个")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--crop", help="内容区 x0,y0,x1,y1（占画面比例），默认取 series.json")
    ap.add_argument("--project")
    ap.add_argument("--freeze", type=float, default=4.0)
    ap.add_argument("--blank", type=float, default=1.0)
    ap.add_argument("--chars", type=int, default=40)
    ap.add_argument("--no-ocr", action="store_true")
    a = ap.parse_args()
    p = a.project or find_project(Path(a.video).parent)
    crop = [float(x) for x in a.crop.split(",")] if a.crop else load_series(p)["content_crop"]
    from common import load_timing
    T = load_timing(p) if p else None
    skip = [(s["t0"], s["t0"] + s["dur"]) for s in (T or {}).get("scenes", []) if s["id"] == "outro"]
    rep = report(a.video, crop, a.freeze, a.blank, a.chars, not a.no_ocr, skip=skip)
    rep.show()
    sys.exit(1 if rep.bad else 0)


if __name__ == "__main__":
    main()
