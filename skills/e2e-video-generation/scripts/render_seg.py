#!/usr/bin/env python3
"""分段重渲：只重渲 [--from, --to] 这一段，用 ffmpeg 无损换回成片对应区间，并在接缝前后抽帧和原片比对。

    vk render-seg <项目> --from 12.0 --to 18.5 [--input 成片.mp4] [--out 输出.mp4] [--audio] [--quality looks]

为什么要有：定稿后改一句话 / 一个镜头，不想为此把整条片子重渲一遍（慢），也不想让没改的地方的画面悄悄变掉。
HyperFrames 的 `render --start --end` 支持按秒渲一个区间（区间片段从 0 开始，并带上这段的音频），所以：

  1. 在原片里找关键帧，把 [from, to] 向外扩到前后各至少多一个关键帧 [a, b]（视频流拷贝只能在关键帧处切，多出来的填充区用来验证没改的地方没变；
     所以建议整片渲染时带 --keyframe-interval 1，扩出来的边很窄 —— vk render 默认就这么做）；
  2. 用 HyperFrames 只渲 [a, b]；
  3. 原片 [0, a) 和 (b, 结束] 用流拷贝（不重新编码，字节级不变），中间换成新渲的一段，经 MPEG-TS 拼接再封回 mp4；
  4. 音频：默认保留原片整条音轨；加 --audio 才把 [a, b] 的音频也换成新渲的（整条音轨会重新编码一次 AAC，不再是无损）；
  5. 接缝比对：在两个接缝前后各取一帧、[a, from) 与 (to, b] 填充区各取几帧，和原片同一帧比 PSNR / 像素差。
     填充区本该和原片一模一样（你没改那里），低了就说明改动溢出了 --from/--to，或者画面不是确定性渲染的（见 06 A17）。

原片默认是 <项目>/renders/master.mp4（vk render 的产物）；原片先备份成 master.prev.mp4，输出默认覆盖 master.mp4。
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import fmt_t, hf_cmd, probe, require_local_gsap, run, without_preview  # noqa: E402
import idcheck  # noqa: E402

PSNR_OK = 35.0       # 接缝 / 填充区的 PSNR 下限（流拷贝区域是 ∞；重新编码的段落一般 40+）


def keyframes(video):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", video])
    ts = []
    for line in r.stdout.splitlines():
        p = line.split(",")
        if len(p) >= 2 and "K" in p[1]:
            try:
                ts.append(float(p[0]))
            except ValueError:
                pass
    return sorted(ts)


def frame_rgb(video, idx, w, h):
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select=eq(n\\,{idx})", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(np.int16) if len(raw) == w * h * 3 else None


def compare(a, b):
    """(PSNR dB, 差>8 的像素占比, 最大差)。"""
    if a is None or b is None:
        return None
    d = np.abs(a - b)
    mse = float((d.astype(np.float32) ** 2).mean())
    psnr = math.inf if mse == 0 else 10 * math.log10(255 ** 2 / mse)
    return psnr, float((d.max(axis=2) > 8).mean()), int(d.max())


def to_ts(src, dst, extra=()):
    r = run(["ffmpeg", "-v", "error", "-y", *extra, "-i", src, "-map", "0:v:0", "-an", "-c:v", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "mpegts", dst])
    if r.returncode:
        sys.exit(f"转 TS 失败：{r.stderr[-400:]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--from", dest="t0", type=float, required=True)
    ap.add_argument("--to", dest="t1", type=float, required=True)
    ap.add_argument("--input", help="原片，默认 <项目>/renders/master.mp4")
    ap.add_argument("--out", help="输出，默认覆盖原片（原片备份为 .prev.mp4）")
    ap.add_argument("--audio", action="store_true", help="同时把 [a,b] 的音频换成新渲的（整条音轨重新编码）")
    ap.add_argument("--quality", help="HyperFrames 的 --quality，默认沿用 renders/master.json 里记的（没有就 looks）")
    ap.add_argument("--keep", action="store_true", help="保留临时目录（排查用）")
    a = ap.parse_args()

    proj = Path(a.project).resolve()
    master = Path(a.input).resolve() if a.input else proj / "renders/master.mp4"
    if not master.exists():
        sys.exit(f"找不到原片 {master}：先 vk render {proj}（或 --input 指定）")
    require_local_gsap(proj)
    dups = idcheck.duplicate_ids(proj)
    if dups:
        sys.exit(idcheck.format_issues(dups))
    if a.t1 <= a.t0:
        sys.exit("--to 要大于 --from")
    pr = probe(master)
    fps, W, H, dur = pr["fps"], pr["w"], pr["h"], pr["duration"]
    meta_f = proj / "renders/master.json"
    meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
    quality = a.quality or meta.get("quality", "looks")

    kf = keyframes(master)
    if not kf:
        sys.exit("读不到原片的关键帧")
    a_t = max([k for k in kf if k <= a.t0 - 1e-3] or [0.0])        # 至少多留一个关键帧间隔的填充，才有地方验证「没改的地方没变」
    nxt = [k for k in kf if k >= a.t1 + 1e-3]
    b_t = min(nxt) if nxt else dur
    b_is_end = not nxt or b_t >= dur - 1 / fps
    print(f"原片 {master.name}：{W}×{H} @ {fps:g} fps，{dur:.2f} 秒，{len(kf)} 个关键帧")
    print(f"要改 [{a.t0:g}, {a.t1:g}] → 向外扩到关键帧 [{a_t:g}, {b_t:g}]（多渲 {a.t0 - a_t:.2f} + {b_t - a.t1:.2f} 秒）")
    if (b_t - a_t) > 0.6 * dur:
        print("△ 扩出来的区间超过全片 60%：整片渲染时带 --keyframe-interval 1（vk render 默认带）能让扩边更窄")

    tmp = Path(tempfile.mkdtemp(prefix="evg_seg_"))
    try:
        seg = tmp / "seg.mp4"
        cmd = [*hf_cmd(proj), "render", ".", "--start", f"{a_t:g}", "-o", str(seg), "--fps", f"{fps:g}", "--quality", quality,
               "--keyframe-interval", "1", "--quiet"]
        if not b_is_end:
            cmd += ["--end", f"{b_t:g}"]
        print("$ " + " ".join(cmd))
        with without_preview(proj):
            r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode or not seg.exists():
            sys.exit(f"HyperFrames 渲染失败：\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        sp = probe(seg)
        if (sp["w"], sp["h"]) != (W, H) or abs(sp["fps"] - fps) > 0.01:
            sys.exit(f"新渲的段落规格 {sp['w']}×{sp['h']}@{sp['fps']:g} 和原片 {W}×{H}@{fps:g} 不一致，没法拼")
        exp = (b_t - a_t)
        print(f"新渲的段落：{sp['duration']:.2f} 秒（期望 {exp:.2f}）")

        parts = []
        if a_t > 1e-3:
            head = tmp / "head.ts"
            to_ts(master, head, ["-t", f"{a_t:.6f}"])
            parts.append(head)
        segts = tmp / "seg.ts"
        to_ts(seg, segts)
        parts.append(segts)
        if not b_is_end:
            tail = tmp / "tail.ts"
            to_ts(master, tail, ["-ss", f"{b_t:.6f}"])
            parts.append(tail)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        joined = tmp / "joined.mp4"
        r = run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", joined])
        if r.returncode:
            sys.exit(f"拼接失败：{r.stderr[-500:]}")

        out = Path(a.out).resolve() if a.out else master
        prev = master.with_name(master.stem + ".prev.mp4")
        if out == master:
            shutil.copy2(master, prev)
        orig = prev if out == master else master
        # 音轨
        if a.audio and pr["has_audio"]:
            if b_is_end:
                af = f"[1:a]atrim=0:{a_t:.6f},asetpts=PTS-STARTPTS[h];[2:a]asetpts=PTS-STARTPTS[m];[h][m]concat=n=2:v=0:a=1[a]"
            else:
                af = (f"[1:a]asplit=2[o1][o2];[o1]atrim=0:{a_t:.6f},asetpts=PTS-STARTPTS[h];[2:a]asetpts=PTS-STARTPTS[m];"
                      f"[o2]atrim=start={b_t:.6f},asetpts=PTS-STARTPTS[t];[h][m][t]concat=n=3:v=0:a=1[a]")
            cmd = ["ffmpeg", "-v", "error", "-y", "-i", joined, "-i", orig, "-i", seg, "-filter_complex", af, "-map", "0:v", "-map", "[a]",
                   "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
        elif pr["has_audio"]:
            cmd = ["ffmpeg", "-v", "error", "-y", "-i", joined, "-i", orig, "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", out]
        else:
            cmd = ["ffmpeg", "-v", "error", "-y", "-i", joined, "-c", "copy", "-movflags", "+faststart", out]
        r = run(cmd)
        if r.returncode:
            sys.exit(f"封装失败：{r.stderr[-500:]}")
        print(f"✓ 已写出 {out}" + (f"（原片备份 {prev}）" if out == master else ""))

        # ---- 比对 ----
        po = probe(out)
        n_orig = int(round(probe(orig)["duration"] * fps))
        n_new = int(round(po["duration"] * fps))
        print(f"帧数：原片约 {n_orig}，新片约 {n_new}；时长 {probe(orig)['duration']:.3f} → {po['duration']:.3f} 秒")
        ok_all = True
        if abs(po["duration"] - probe(orig)["duration"]) > 2 / fps:
            ok_all = False
            print("✗ 新片时长和原片不一致（超过 2 帧）：接缝处可能丢帧或重复帧，别用这个输出")
        ia, ib = int(round(a_t * fps)), int(round(b_t * fps))
        i0, i1 = int(round(a.t0 * fps)), int(round(a.t1 * fps))
        probes = []
        if ia > 0:
            probes.append(("接缝 1 前一帧（流拷贝区）", ia - 1, True))
        probes.append(("接缝 1 后一帧（新渲区）", ia, ia < i0))
        if not b_is_end:
            probes.append(("接缝 2 前一帧（新渲区）", ib - 1, ib - 1 > i1))
            probes.append(("接缝 2 后一帧（流拷贝区）", ib, True))
        for lab, lo, hi in (("填充区(前)", ia, i0), ("填充区(后)", i1 + 1, ib - 1)):
            if hi - lo >= 2:
                for k in sorted({lo + (hi - lo) // 3, lo + 2 * (hi - lo) // 3}):
                    probes.append((f"{lab} 第 {k} 帧 ({fmt_t(k / fps)})", k, True))
        mid = (i0 + i1) // 2
        probes.append((f"改动区中间 第 {mid} 帧 ({fmt_t(mid / fps)})", mid, None))
        print(f"{'位置':36} {'PSNR':>8} {'差>8像素':>9} {'最大差':>6}")
        for lab, idx, expect_same in probes:
            c = compare(frame_rgb(orig, idx, W, H), frame_rgb(out, idx, W, H))
            if c is None:
                print(f"△ {lab:34} 读不出这一帧")
                continue
            ps, frac, mx = c
            ps_s = "∞" if math.isinf(ps) else f"{ps:.1f}"
            if not expect_same:
                tag = "（改动区，有差别是对的）" if ps < PSNR_OK else "（改动区和原片几乎一样：确认真的改了？）"
            elif ps >= PSNR_OK:
                tag = "✓"
            else:
                tag = "✗ 本该和原片一致"
                ok_all = False
            print(f"{lab:36} {ps_s:>8} {frac:9.2%} {mx:6d}  {tag}")
        print("结论：" + ("接缝和填充区都和原片一致 ✓" if ok_all else "✗ 有本该不变的帧变了：检查 --from/--to 是否覆盖了全部改动，以及画面是不是确定性渲染（06 A17）"))
        sys.exit(0 if ok_all else 1)
    finally:
        if a.keep:
            print(f"临时目录保留在 {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
