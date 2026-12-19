#!/usr/bin/env python3
"""vk qa：成片的 L1 程序检查，一条命令出一份通过 / 提醒 / 不通过报告（06 的 A34）。不调模型、不花钱。

  vk qa <成片.mp4> [--project 目录] [--final] [--duration 10-600] [--size 1080x1440] [--fps 30] [--json] [--no-ocr] [--against 定稿.mp4]

查什么（编号对应 06-checklist.md）：
  A32 成片规格     能完整解码；有视频流和音频流；分辨率 = 声明画幅；帧率误差 ≤ 0.01；时长在声明区间内
  A02/A03/A04 …    第 0 秒开口、前 15 秒不自我介绍、第一帧非空、片尾、系列包（找得到项目时，复用 gate.py）
  A06/A40 A07      空屏、黑屏、字多（lint.py；字多要 OCR）
  A01 页面数字     可见文字里的阿拉伯数字在 materials/facts.md 里找不到就提醒；中文数字与图形未覆盖
  A08/A09/A13      页面文字源码扫描：占位/代码字、说明小词、网址/站外导流；空容器和图片文字仍需人工
  A15/A16 转场     页间 data-transition 与跨幕重叠声明的整屏淡入淡出 / 类型构成统计；缺省页转场列出但不计入
  A20/A21 时间线   读取 materials/timeline.json（vk timeline 生成）：镜头时长与末元素停留；按 data-annot 检查箭头/框/指针/飞入
  A10 安全区       每 0.5 秒抽帧，连续 ≥ 2 帧压线才报
  A12/A14/A05      运动活跃度：每 0.5 秒一帧、80×45 灰度帧差，报最长冻结秒数和活跃帧占比；开场 0–5 秒不能整段静止
  A19 交接闪       每 0.1 秒抽 80×45 灰度帧，列出亮度近黑/近白跳变和帧差尖峰候选，以及 <1.5 秒场景，供人工复核
  A33 重渲染比对   与 --against 指定的定稿版解码后逐帧取 MD5；帧数或任一帧不同即不通过，并列出差异区间
  A38 音轨/响度    峰值高于 −50 dBFS；响度 series.json 的 lufs ±1（默认 −16）；真峰值 ≤ −1 dBTP
  A39/A27 旁白     人声占比 ≥ 50%；除片尾外无人声空档 ≤ 20 秒；1–3 秒的空档列出来当「拖」提醒
  A17 确定性       index.html / compositions / assets 的脚本里不许有 Date.now、Math.random、performance.now
默认「未出片的人声版」响度只给提醒（还没配乐、没归一）；vk deliver 出片后用 --final，响度不达标算不通过。
退出码：有 ✗ = 1。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio  # noqa: E402
import gate  # noqa: E402
import lint  # noqa: E402
import safe_area  # noqa: E402
import timeline as timeline_ir  # noqa: E402
from common import (Report, decode_ok, find_project, fmt_t, gray_frames, load_series, load_timing, probe, read_audio, run)  # noqa: E402

# 阈值：以 06-checklist.md 为准（编号见各检查）
FREEZE_WARN, FREEZE_FAIL, FREEZE_DIFF = 3.0, 4.0, 0.15     # A12
ACTIVE_MIN = 0.70                                          # A14（推断）
VOICE_RATIO_MIN, MAX_SILENCE, PAUSE_DRAG = 0.50, 20.0, 1.0   # A39 / A27
PEAK_MIN_DB, TP_MAX = -50.0, -1.0                          # A38
FPS_TOL = 0.01                                             # A32
SAFE_CONSEC = 2                                            # A10
BAD_API = re.compile(r"\b(Date\.now|Math\.random|performance\.now)\b")   # A17
HANDOFF_FPS = 10                                           # A19：每 0.1 秒一帧
HANDOFF_DIFF_MIN, HANDOFF_DIFF_PROM = 12.0, 8.0            # A19：帧差尖峰（80×45 灰度，0–255）
HANDOFF_DIP_MIN, HANDOFF_BLACK = 20.0, 70.0                # A19：亮度近黑跳变
HANDOFF_RISE_MIN, HANDOFF_WHITE = 20.0, 185.0              # A19：亮度近白跳变
HANDOFF_MIN_SCENE = 1.5                                    # A19：场景最短时长


COPY_PLACEHOLDER = re.compile(r"(?<![A-Za-z])(?:TODO|TBD|NaN)(?![A-Za-z])|undefined|待补|占位", re.I)  # A08
COPY_SMALL = re.compile(r"示意|推算|推测|出处|口径")          # A09
COPY_LINK = re.compile(r"https?://|www\.|github|公众号|加微信|扫码|二维码|搜一搜|搜索\s*[「“\"']|搜\s*[「“\"']", re.I)  # A13
_NUMBER = re.compile(r"(?<![A-Za-z0-9])(\d[\d,]*(?:\.\d+)?)(?![A-Za-z0-9])")
_NUMBER_LABEL = re.compile(r"(?:图|表|NO\.?|No\.?|METRIC|TEAM|ROLE|SYMPTOM|task-|TASK-)\s*$")
TRANSITION_SHARE, TRANSITION_MIN_TYPES = 0.50, 3           # A15/A16
A20_MIN_SCENE, A20_MIN_HOLD = 1.5, 0.30                    # A20
A21_TIP_TOL, A21_BOX_TOL, A21_FLY_TOL, A21_JUMP_TOL = 10.0, 8.0, 8.0, 6.0   # A21


def check_spec(r, video, pr, cfg, size=None, fps=None, dur=None):
    err = decode_ok(video)
    if err:
        r.fail("A32", f"不能完整解码：{err}")
        return False
    if not pr.get("has_video"):
        r.fail("A32", "没有视频流")
        return False
    r.ok("A32", f"能完整解码，{pr['w']}×{pr['h']} @ {pr['fps']:.2f} fps，{pr['duration']:.1f} 秒")
    if not pr.get("has_audio"):
        r.fail("A32", "没有音频流（讲解视频要有配音音轨）")
    w, h = size or cfg["canvas"]
    if (pr["w"], pr["h"]) != (w, h):
        r.fail("A32", f"分辨率 {pr['w']}×{pr['h']} ≠ 声明的 {w}×{h}")
    f = fps or cfg["fps"]
    if abs(pr["fps"] - f) > FPS_TOL:
        r.fail("A32", f"帧率 {pr['fps']:.3f} 与声明的 {f} 误差 > {FPS_TOL}")
    lo, hi = dur or cfg["duration_range"]
    if not lo <= pr["duration"] <= hi:
        r.fail("A32", f"时长 {pr['duration']:.1f} 秒不在声明区间 {lo:g}–{hi:g} 秒（短 demo 用 --duration 调）")
    return True


def check_safe(r, video, pr, cfg, skip=()):
    qw, qh = pr["w"] // 4 // 2 * 2, pr["h"] // 4 // 2 * 2
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-an", "-vf", f"fps=2,scale={qw}:{qh}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    n = len(raw) // (qw * qh * 3)
    if not n:
        return
    fr = np.frombuffer(raw[: n * qw * qh * 3], np.uint8).reshape(n, qh, qw, 3)
    cfgq = [v * qw / pr["w"] for v in cfg["safe_area"]] if cfg["safe_area"] else None
    hits = {k: [] for k in safe_area.NAMES}
    for i in range(n):
        if any(a - 0.25 <= i / 2 <= b + 0.25 for a, b in skip):     # 全屏真人出镜整屏都是人像，不按「压进安全区」查
            continue
        got = {nm for nm, _ in safe_area.scan(fr[i], cfgq, scale=1)}
        for k in hits:
            hits[k].append(k in got)
    bad = []
    for k, m in hits.items():
        for s, e in lint.runs(m, SAFE_CONSEC):
            bad.append(f"{safe_area.NAMES[k]} {fmt_t(s / 2)}–{fmt_t(e / 2)}")
    if bad:
        r.fail("A10", "内容压进安全区外：" + "；".join(bad[:6]) + ("…" if len(bad) > 6 else "") + "（范围见 safe_area.py / series.json 的 safe_area）")
    else:
        r.ok("A10", "要看清的内容都在安全区内")


def check_motion(r, video, pr, cfg):
    crop = lint.crop_filter(pr, cfg["content_crop"])
    fr = gray_frames(video, 80, 45, 2, vf_pre=crop)
    if len(fr) < 3:
        r.warn("A14", "视频太短，没法算运动活跃度")
        return
    diff = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))          # diff[i] = 第 i 帧到第 i+1 帧
    still = diff < FREEZE_DIFF
    runs_ = lint.runs(still, 1)
    longest = max(((e - s) * 0.5 for s, e in runs_), default=0.0)
    where = next(((s * 0.5, e * 0.5) for s, e in runs_ if (e - s) * 0.5 == longest), None)
    active = float((~still).mean())
    loc = f"（{fmt_t(where[0])}–{fmt_t(where[1])}）" if where and longest else ""
    if longest >= FREEZE_FAIL:
        r.fail("A12", f"最长冻结 {longest:.1f} 秒{loc} ≥ {FREEZE_FAIL:g} 秒：画面停着、口播在继续")
    elif longest >= FREEZE_WARN:
        r.warn("A12", f"最长冻结 {longest:.1f} 秒{loc}，≥ {FREEZE_WARN:g} 秒提前提醒")
    else:
        r.ok("A12", f"最长冻结 {longest:.1f} 秒（< {FREEZE_WARN:g} 秒）")
    msg = f"活跃帧占比 {active:.0%}"
    (r.ok if active >= ACTIVE_MIN else r.warn)("A14", msg + ("" if active >= ACTIVE_MIN else f" < {ACTIVE_MIN:.0%}：整体偏呆板"))
    # A05 开场：0–5 秒不能整段静止；第 10 秒前至少换一次画面（0–5 与 5–10 两窗的平均画面要有差别）
    k = int(5 / 0.5)
    if len(diff) >= k and (diff[:k] < FREEZE_DIFF).all():
        r.fail("A05", "0–5 秒整段静止：开场就该动起来")
    elif len(fr) >= 2 * k:
        a, b = fr[:k].mean(axis=0), fr[k:2 * k].mean(axis=0)
        if np.abs(a - b).mean() < 1.0:
            r.warn("A05", "第 10 秒前画面签名没变过（0–5 秒和 5–10 秒几乎一样）")
        else:
            r.ok("A05", "开场有运动，10 秒内换过画面")
    else:
        r.ok("A05", "开场有运动")


def flash_candidates(frames, fps=HANDOFF_FPS):
    """A19：从灰度帧序列列交接闪候选。返回 [(秒, 类型, 数值说明)]。只列候选，真假由人复核。"""
    if len(frames) < 3:
        return []
    luma = frames.mean(axis=(1, 2))
    diff = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    out = []
    for i in range(1, len(luma) - 1):
        prev, cur, nxt = luma[i - 1], luma[i], luma[i + 1]
        drop = min(prev, nxt) - cur
        if cur <= HANDOFF_BLACK and drop >= HANDOFF_DIP_MIN:
            out.append((i / fps, "亮度近黑", f"均值 {cur:.0f}，比相邻暗 {drop:.0f}"))
        rise = cur - max(prev, nxt)
        if cur >= HANDOFF_WHITE and rise >= HANDOFF_RISE_MIN:
            out.append((i / fps, "亮度近白", f"均值 {cur:.0f}，比相邻亮 {rise:.0f}"))
    for i in range(1, len(diff) - 1):
        base = (diff[i - 1] + diff[i + 1]) / 2
        if diff[i] >= HANDOFF_DIFF_MIN and diff[i] - base >= HANDOFF_DIFF_PROM:
            out.append(((i + 0.5) / fps, "帧差尖峰", f"{diff[i]:.0f}（前后均值 {base:.0f}）"))
    return sorted(out)


def short_scenes(timing, min_len=HANDOFF_MIN_SCENE):
    """A19：timing.json 里短于 min_len 的场景，返回 [(id, 起始秒, 时长)]。"""
    return [(s.get("id", "?"), float(s.get("t0", 0)), float(s.get("dur", 0)))
            for s in (timing or {}).get("scenes", []) if float(s.get("dur", 0)) < min_len]


def check_handoff(r, video, project=None):
    """A19：列出交接闪候选和过短场景；都只是提醒，不判定真假。"""
    frames = gray_frames(video, 80, 45, HANDOFF_FPS)
    cand = flash_candidates(frames)
    timing = load_timing(project) if project else None
    short = short_scenes(timing) if timing else []
    if cand:
        parts = [f"{fmt_t(t)} {kind}（{detail}）" for t, kind, detail in cand]
        r.warn("A19", f"交接闪候选 {len(cand)} 处，需人工复核：" + "；".join(parts))
    if short:
        parts = [f"{sid} {fmt_t(t0)}（{dur:.2f} 秒）" for sid, t0, dur in short]
        r.warn("A19", f"场景不足 {HANDOFF_MIN_SCENE:g} 秒：" + "；".join(parts))
    if not cand and not short:
        suffix = "" if timing else "（未找到项目，短场景未查）"
        r.ok("A19", f"未发现亮度/帧差尖峰候选{suffix}" + ("" if not timing else f"，场景均 ≥{HANDOFF_MIN_SCENE:g} 秒"))


def frame_hashes(video):
    """A33：用 framemd5 对解码后的每一帧取像素 MD5，返回 (哈希列表, 错误文本)。"""
    p = run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0", "-f", "framemd5", "-"])
    if p.returncode != 0:
        return [], (p.stderr or "ffmpeg framemd5 失败").strip()[:300]
    hashes = []
    for line in p.stdout.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split(",")
        if len(cols) >= 6:
            hashes.append(cols[-1].strip())
    if not hashes:
        return [], "ffmpeg 没有解码出视频帧"
    return hashes, None


def frame_diff_runs(new_hashes, base_hashes):
    """A33：返回两串帧哈希中不一致的连续区间 [start, end)；帧数不同返回 None。"""
    if len(new_hashes) != len(base_hashes):
        return None
    runs = []
    start = None
    for i, (a, b) in enumerate(zip(new_hashes, base_hashes)):
        if a != b:
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(new_hashes)))
    return runs


def check_rerender(r, video, pr, base):
    """A33：新成片与定稿版解码后逐帧比对视频帧；不一致或帧数不同不通过。"""
    base = Path(base).resolve()
    if not base.is_file():
        r.fail("A33", f"找不到定稿版：{base}")
        return
    bp = probe(base)
    if bp.get("error"):
        r.fail("A33", f"定稿版探测失败：{bp['error']}")
        return
    if not bp.get("has_video"):
        r.fail("A33", "定稿版没有视频流")
        return
    if (pr["w"], pr["h"]) != (bp["w"], bp["h"]):
        r.fail("A33", f"分辨率不同：新片 {pr['w']}×{pr['h']}，定稿 {bp['w']}×{bp['h']}；请用同一画幅出片")
        return
    if abs(pr["fps"] - bp["fps"]) > FPS_TOL:
        r.fail("A33", f"帧率不同：新片 {pr['fps']:.2f}，定稿 {bp['fps']:.2f}；无法逐帧对齐")
        return
    a, err = frame_hashes(video)
    if err:
        r.fail("A33", f"新片逐帧解码失败：{err}")
        return
    b, err = frame_hashes(base)
    if err:
        r.fail("A33", f"定稿版逐帧解码失败：{err}")
        return
    runs = frame_diff_runs(a, b)
    if runs is None:
        r.fail("A33", f"帧数不同：新片 {len(a)} 帧，定稿 {len(b)} 帧")
        return
    if not runs:
        r.ok("A33", f"{len(a)} 帧与定稿版逐帧一致")
        return
    fps = pr["fps"] or 30.0
    total = sum(e - s for s, e in runs)
    spans = "；".join(f"{fmt_t(s / fps)}–{fmt_t(e / fps)}（{e - s} 帧）" for s, e in runs)
    r.fail("A33", f"{total} 帧与定稿版不一致（{len(runs)} 段，只比视频帧）：{spans}")


def voice_activity(video):
    """能量 VAD：30 ms 帧 RMS，阈值 = 90 分位 − 16 dB（配乐压低后仍在其下），短于 0.25 秒的空隙并入人声。返回 (起止区间列表, 总长秒数)。"""
    sr = 16000
    x = read_audio(video, sr)
    if not len(x):
        return [], 0.0
    hop = int(0.03 * sr)
    n = len(x) // hop
    rms = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1)) + 1e-9
    db = 20 * np.log10(rms)
    thr = max(np.percentile(db, 90) - 16, -55.0)
    on = db > thr
    segs = [(s * 0.03, e * 0.03) for s, e in lint.runs(on, 1)]
    merged = []
    for s, e in segs:
        if merged and s - merged[-1][1] < 0.25:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged, n * 0.03


def check_narration(r, video, pr, project):
    segs, total = voice_activity(video)
    if not segs:
        r.fail("A39", "检测不到人声")
        return
    spoken = sum(e - s for s, e in segs)
    ratio = spoken / max(total, 1e-6)
    (r.ok if ratio >= VOICE_RATIO_MIN else r.fail)("A39", f"人声占比 {ratio:.0%}" + ("" if ratio >= VOICE_RATIO_MIN else f" < {VOICE_RATIO_MIN:.0%}：讲解视频没有旁白就不是讲解"))
    T = load_timing(project) if project else None
    outro0 = next((s["t0"] for s in T["scenes"] if s["id"] == "outro"), None) if T else None
    tail_free = outro0 if outro0 is not None else total - 6
    gaps = [(segs[i][1], segs[i + 1][0]) for i in range(len(segs) - 1)]
    gaps = [(s, e) for s, e in gaps if s < tail_free]               # 片尾不算
    longest = max(gaps, key=lambda g: g[1] - g[0], default=None)
    if longest and longest[1] - longest[0] > MAX_SILENCE:
        r.fail("A39", f"无人声空档 {longest[1] - longest[0]:.1f} 秒（{fmt_t(longest[0])}–{fmt_t(longest[1])}）> {MAX_SILENCE:g} 秒")
    else:
        r.ok("A39", f"最长无人声空档 {(longest[1] - longest[0]) if longest else 0:.1f} 秒（≤ {MAX_SILENCE:g} 秒）")
    drag = [(s, e) for s, e in gaps if PAUSE_DRAG < e - s <= 3.0]
    if drag:
        r.warn("A27", "停顿偏拖（1–3 秒）：" + "；".join(f"{fmt_t(s)}–{fmt_t(e)}" for s, e in drag[:5]) + "。>3 秒的当作故意留的空镜不报")
    else:
        r.ok("A27", "没有 1–3 秒的拖沓停顿")


def check_loudness(r, video, cfg, final):
    pk = audio.sample_peak_db(video)
    if pk <= PEAK_MIN_DB:
        r.fail("A38", f"音轨峰值只有 {pk:.1f} dBFS（≤ {PEAK_MIN_DB:g}）：基本是静音")
        return
    r.ok("A38", f"音轨峰值 {pk:.1f} dBFS（> {PEAK_MIN_DB:g}）")
    m = audio.measure(video)
    if not m:
        r.warn("A38", "测不出响度")
        return
    I, LRA, TP = m
    tgt = cfg["lufs"]
    bad = []
    if abs(I - tgt) > 1:
        bad.append(f"响度 {I:.1f} LUFS 偏离 {tgt:g} ±1")
    if TP > TP_MAX:
        bad.append(f"真峰值 {TP:.1f} dBTP > {TP_MAX:g}")
    if not bad:
        r.ok("A38", f"响度 {I:.1f} LUFS · LRA {LRA:.1f} · 真峰值 {TP:.1f} dBTP")
    elif final:
        r.fail("A38", "；".join(bad))
    else:
        r.warn("A38", "；".join(bad) + "（未出片版本，vk deliver 会归一；出片后再用 --final 查）")


def check_source(r, project):
    if not project:
        r.warn("A17", "没找到画面项目，没法检查源码里的 Date.now / Math.random")
        return
    files = [project / "index.html", *sorted((project / "compositions").glob("**/*.html")), *sorted((project / "assets").glob("*.js"))]
    files = [f for f in files if f.exists() and f.name != "timing.js" and "gsap" not in f.name]
    hits = []
    for f in files:
        txt = f.read_text(encoding="utf-8", errors="ignore")
        txt = re.sub(r"/\*.*?\*/|<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), txt, flags=re.S)
        txt = re.sub(r"(?<![:\"'])//[^\n]*", "", txt)
        for i, line in enumerate(txt.splitlines(), 1):
            for m in BAD_API.finditer(line):
                hits.append(f"{f.relative_to(project)}:{i} {m.group(1)}")
    if hits:
        r.fail("A17", "渲染必须可重复，源码里不许用时间戳和随机数：" + "；".join(hits[:6]) + "（需要随机请用固定种子的自写伪随机）")
    else:
        r.ok("A17", f"{len(files)} 个源码文件里没有 Date.now / Math.random / performance.now")


class _VisibleText(HTMLParser):
    """A08/A09/A13：收集 HTML 里会出现在画面上的文字；跳过 head/script/style/noscript。"""
    SKIP = {"head", "script", "style", "noscript"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag.lower() in self.SKIP:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if self.skip:
            return
        text = " ".join(data.split())
        if text:
            self.chunks.append((self.getpos()[0], text))


def visible_text(html):
    """返回 [(源码行号, 可见文字块)]；只读 HTML，不渲染。"""
    p = _VisibleText()
    p.feed(html)
    p.close()
    return p.chunks


def _copy_files(project):
    files = [project / "index.html"]
    comp = project / "compositions"
    if comp.is_dir():
        files += sorted(comp.glob("**/*.html"))
    # 字幕是口播的副本，不应把旁白里的话当成画面说明词
    return [f for f in files if f.exists() and f.name != "captions.html"]


def _copy_hits(project, files, pattern):
    hits = []
    for f in files:
        rel = f.relative_to(project).as_posix()
        for line, text in visible_text(f.read_text(encoding="utf-8", errors="ignore")):
            if pattern.search(text):
                hits.append((rel, line, text[:36].replace("\n", " ")))
    return hits


def check_copy(r, project):
    """A08/A09/A13：页面可见文字的源码扫描。不依赖 OCR；空容器和图片里的字仍需人工/渲染检查。"""
    if not project:
        r.warn("A08", "没找到画面项目，A08/A09/A13 页面文字未检查")
        return
    project = Path(project)
    files = _copy_files(project)
    if not files:
        r.warn("A08", "没找到 index.html / compositions，A08/A09/A13 页面文字未检查")
        return
    for code, pattern, bad, label in (
        ("A08", COPY_PLACEHOLDER, r.fail, "页面文字出现占位/代码字"),
        ("A09", COPY_SMALL, r.warn, "页面文字出现说明小词（需人工确认）"),
        ("A13", COPY_LINK, r.fail, "页面文字出现网址或站外导流"),
    ):
        hits = _copy_hits(project, files, pattern)
        if hits:
            shown = "；".join(f"{rel}:{line} {text}" for rel, line, text in hits[:6])
            bad(code, f"{label}：" + shown + ("…" if len(hits) > 6 else ""))
        elif code == "A08":
            r.ok("A08", "页面文字未见 TODO/TBD/undefined/NaN/待补/占位（空容器未自动检查）")
        elif code == "A09":
            r.ok("A09", "页面文字未见 出处/口径/示意/推算/推测")
        else:
            r.ok("A13", "页面文字未见网址或站外导流")


def _number_token(text):
    """数字统一成 10 / 2 / 23.5 这种形式，忽略千分位和末尾的 .0。"""
    text = text.replace(",", "")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def page_numbers(files):
    """A01 的源码部分：抽取页面可见文字里的阿拉伯数字。"""
    found = set()
    for f in files:
        for _, text in visible_text(f.read_text(encoding="utf-8", errors="ignore")):
            for m in _NUMBER.finditer(text):
                raw = m.group(1)
                if raw == "0" or (raw.startswith("0") and "." not in raw):
                    continue                           # 01/06、001 这类编号
                before = text[max(0, m.start() - 12):m.start()]
                if _NUMBER_LABEL.search(before):
                    continue                           # 图 13、METRIC 01、task-01
                found.add(_number_token(raw))
    return found


def check_numbers(r, project):
    """A01 部分检查：页面可见文字里的阿拉伯数字能否在 facts.md 找到。中文数字和图形不在内。"""
    if not project:
        r.warn("A01", "没找到画面项目，A01 页面数字未核对")
        return
    project = Path(project)
    facts_path = project / "materials/facts.md"
    files = _copy_files(project)
    if not facts_path.exists():
        r.warn("A01", f"没找到 {facts_path}，页面数字未核对")
        return
    pages = page_numbers(files)
    if not pages:
        r.ok("A01", "页面文字没有阿拉伯数字")
        return
    facts = set()
    for line in facts_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        facts.update(_number_token(m.group(1)) for m in _NUMBER.finditer(line))
    missing = sorted(pages - facts, key=lambda x: (float(x), x))
    if missing:
        r.warn("A01", "页面数字未在 facts.md 找到（页码/图号等已跳过，请人工确认）：" + "、".join(missing[:12])
               + ("…" if len(missing) > 12 else ""))
    else:
        r.ok("A01", "页面阿拉伯数字都能在 facts.md 找到（页码/图号已跳过；中文数字和图形未核对）")


class _Markup(HTMLParser):
    """收集页面容器、场景根和 index 里带 data-scene 的片段。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.plates = []
        self.root = None
        self.scene_clips = []

    def handle_starttag(self, tag, attrs):
        d = {k: (v if v is not None else "") for k, v in attrs}
        if "plate" in set(d.get("class", "").split()):
            self.plates.append(d)
        if self.root is None and d.get("id") == "root":
            self.root = d
        if "data-scene" in d:
            self.scene_clips.append(d)


def transition_kind(value):
    """把 push-up / wipe-right / fade / cut 归一成 A15/A16 统计的转场家族；不认识的返回 None。"""
    t = str(value or "fade").strip() or "fade"
    if t in ("fade", "cut"):
        return t
    if re.fullmatch(r"(push|wipe)-(up|down|left|right)", t):
        return t.split("-", 1)[0]
    return None


def page_transitions(html):
    """返回 (已声明的页切换 [(页 id, 类型)], 未声明的页 id 列表)；第一页不算转场。"""
    p = _Markup()
    p.feed(html)
    p.close()
    counted, missing = [], []
    for i, el in enumerate(p.plates[1:], 2):
        label = el.get("id") or f"第{i}页"
        if "data-transition" in el:
            counted.append((label, el.get("data-transition") or "fade"))
        else:
            missing.append(label)
    return counted, missing


def _scene_clips(project, timing):
    clips = []
    idx = project / "index.html"
    if idx.exists():
        p = _Markup()
        p.feed(idx.read_text(encoding="utf-8", errors="ignore"))
        p.close()
        clips = list(p.scene_clips)
    if not clips and timing:
        clips = [{"data-scene": s.get("id", ""), "data-composition-src": f"compositions/{s.get('id', '')}.html"}
                 for s in timing.get("scenes", [])]
    return clips


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def transition_facts(project, cfg):
    """A15/A16：统计页间与幕间转场。页间只认 .plate 上声明的 data-transition；幕间按重叠和 sceneIn 识别。"""
    project = Path(project)
    timing = load_timing(project) or {}
    tmap = {str(s.get("id")): s for s in timing.get("scenes", []) if s.get("id") is not None}
    counts = Counter()
    missing_pages, unknown = [], []
    prev_end = None
    overlap_cfg = _float_or_none(cfg.get("scene_overlap", 0)) or 0.0

    for i, clip in enumerate(_scene_clips(project, timing)):
        sid = str(clip.get("data-scene") or "?")
        t = tmap.get(sid, {})
        src = clip.get("data-composition-src") or f"compositions/{sid}.html"
        f = project / src
        try:
            rel = f.relative_to(project).as_posix()
        except ValueError:
            rel = f.name
        start = _float_or_none(clip.get("data-start"))
        t0 = _float_or_none(t.get("t0"))
        if start is None or (start == 0 and t0 and t0 > 0):
            start = t0
        dur = _float_or_none(clip.get("data-duration"))
        if not dur or dur <= 0:
            dur = _float_or_none(t.get("dur"))

        text = f.read_text(encoding="utf-8", errors="ignore") if f.exists() else ""
        root_type, scene_in = None, False
        if text:
            p = _Markup()
            p.feed(text)
            p.close()
            scene_in = bool(re.search(r"\bsceneIn\s*\(", text))
            if p.root is not None and "data-transition" in p.root:
                root_type = p.root.get("data-transition") or "fade"
            counted, missing = page_transitions(text)
            for label, typ in counted:
                kind = transition_kind(typ)
                if kind:
                    counts[kind] += 1
                else:
                    unknown.append((f"{rel}#{label}", typ))
            missing_pages.extend(f"{rel}#{label}" for label in missing)

        if i > 0:
            overlap = overlap_cfg > 0
            if not overlap and prev_end is not None and start is not None:
                overlap = prev_end > start + 1e-6
            typ = (root_type or ("fade" if scene_in else "cut")) if overlap else "cut"
            kind = transition_kind(typ)
            if kind:
                counts[kind] += 1
            else:
                unknown.append((rel, typ))

        if start is not None and dur is not None:
            prev_end = start + dur
        else:
            prev_end = None

    return {"counts": counts, "missing_pages": missing_pages, "unknown": unknown}


def check_transitions(r, project, cfg):
    """A15/A16：整屏淡入淡出占比与转场类型多样性。都只提醒，不判失败。"""
    if not project:
        r.warn("A15", "没找到画面项目，A15/A16 转场统计未检查")
        return
    facts = transition_facts(project, cfg)
    counts = facts["counts"]
    total = sum(counts.values())
    missing, unknown = facts["missing_pages"], facts["unknown"]
    notes = []
    if missing:
        notes.append(f"另有 {len(missing)} 处页切换未声明 data-transition，未计入统计（如 {missing[0]}）")
    if unknown:
        sample = "；".join(f"{where} {typ}" for where, typ in unknown[:4])
        notes.append("不认识的转场：" + sample + ("…" if len(unknown) > 4 else ""))
    note = ("；" + "；".join(notes)) if notes else ""

    if not total:
        msg = ("未识别到已声明的转场" + note) if notes else "没有跨幕/整屏页切换，A15/A16 不适用"
        (r.warn if notes else r.ok)("A15", msg)
        (r.warn if notes else r.ok)("A16", msg)
        return

    mix = "、".join(f"{k} {v}/{total}" for k, v in counts.most_common())
    fade = counts.get("fade", 0)
    share = fade / total
    (r.warn if share > TRANSITION_SHARE else r.ok)(
        "A15", f"整屏淡入淡出 {fade}/{total}（{share:.0%}）；类型构成：{mix}" + note)
    top_kind, top_n = counts.most_common(1)[0]
    bad = []
    if top_n / total > TRANSITION_SHARE:
        bad.append(f"{top_kind} {top_n}/{total}（{top_n / total:.0%}）> {TRANSITION_SHARE:.0%}")
    if len(counts) < TRANSITION_MIN_TYPES:
        bad.append(f"类型 {len(counts)} 种 < {TRANSITION_MIN_TYPES} 种")
    if bad:
        r.warn("A16", "；".join(bad) + f"；类型构成：{mix}" + note)
    else:
        r.ok("A16", f"{len(counts)} 种转场；类型构成：{mix}" + note)


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _point_in_rect(point, rect, tol):
    """A point is inside a rendered box, allowing a small antialias tolerance."""
    if not isinstance(point, dict) or not isinstance(rect, dict):
        return False
    x, y = _as_float(point.get("x")), _as_float(point.get("y"))
    left, right = _as_float(rect.get("x")), _as_float(rect.get("right"))
    top, bottom = _as_float(rect.get("y")), _as_float(rect.get("bottom"))
    if None in (x, y, left, right, top, bottom):
        return False
    return left - tol <= x <= right + tol and top - tol <= y <= bottom + tol


def _rect_contains(outer, inner, tol):
    """The outer box (e.g. a highlight frame) contains the inner target box."""
    if not isinstance(outer, dict) or not isinstance(inner, dict):
        return False
    values = (
        _as_float(outer.get("x")), _as_float(outer.get("right")),
        _as_float(inner.get("x")), _as_float(inner.get("right")),
        _as_float(outer.get("y")), _as_float(outer.get("bottom")),
        _as_float(inner.get("y")), _as_float(inner.get("bottom")),
    )
    if None in values:
        return False
    ox, oright, ix, iright, oy, obottom, iy, ibottom = values
    return ox - tol <= ix and oright + tol >= iright and oy - tol <= iy and obottom + tol >= ibottom


def _center(rect):
    if not isinstance(rect, dict):
        return None
    x, y = _as_float(rect.get("x")), _as_float(rect.get("y"))
    w, h = _as_float(rect.get("w")), _as_float(rect.get("h"))
    if None in (x, y, w, h):
        return None
    return {"x": x + w / 2, "y": y + h / 2}


def pacing_issues(ir):
    """A20: scene length and the pause after the last element becomes fully visible."""
    issues, min_dur, min_hold = [], None, None
    scenes = ir.get("scenes", []) if isinstance(ir, dict) else []
    if not scenes:
        return ["没有时间线场景"], None, None
    for sc in scenes:
        sid = sc.get("id", "?")
        if sc.get("missing"):
            issues.append(f"{sid}：缺少浏览器时间线")
            continue
        dur = _as_float(sc.get("dur"))
        if dur is None:
            issues.append(f"{sid}：缺少镜头时长")
            continue
        min_dur = dur if min_dur is None else min(min_dur, dur)
        if dur + 1e-6 < A20_MIN_SCENE:
            issues.append(f"{sid}：镜头 {dur:.2f}s < {A20_MIN_SCENE:.1f}s")
        end = _as_float(sc.get("end"))
        if end is None:
            end = (_as_float(sc.get("t0")) or 0.0) + dur
        latest, latest_name = None, ""
        for el in sc.get("elements", []):
            if not isinstance(el, dict):
                continue
            t = _as_float(el.get("full_visible"))
            if t is None:
                t = _as_float(el.get("first_visible"))
            if t is not None and (latest is None or t > latest):
                latest, latest_name = t, el.get("selector") or el.get("id") or el.get("tag") or "元素"
        for page in sc.get("pages", []):
            if not isinstance(page, dict):
                continue
            t = _as_float(page.get("ready"))
            if t is None:
                t = _as_float(page.get("start"))
            if t is not None and (latest is None or t > latest):
                latest, latest_name = t, f"第 {int(page.get('index', 0)) + 1} 页"
        if latest is None:
            issues.append(f"{sid}：没有可用的可见元素时间")
            continue
        hold = end - latest
        min_hold = hold if min_hold is None else min(min_hold, hold)
        if hold + 1e-6 < A20_MIN_HOLD:
            if hold < 0:
                issues.append(f"{sid}：最后元素 {latest_name} 在 {latest:.2f}s 才完全出现，晚于切走 {abs(hold):.2f}s")
            else:
                issues.append(f"{sid}：最后元素 {latest_name} 在 {latest:.2f}s 完全出现，距切走仅 {hold:.2f}s < {A20_MIN_HOLD:.2f}s")
    return issues, min_dur, min_hold


def annotation_issues(ir):
    """A21: geometry of data-annot arrows, pointers, highlight boxes and flying elements."""
    issues, count = [], 0
    for sc in ir.get("scenes", []) if isinstance(ir, dict) else []:
        if sc.get("missing"):
            issues.append(f"{sc.get('id', '?')}：缺少浏览器时间线，无法检查标注")
            continue
        for a in sc.get("annotations", []):
            if not isinstance(a, dict):
                continue
            count += 1
            label = (f"{sc.get('id', '?')} 幕 {a.get('annot_selector') or '?'}"
                     f"（{a.get('type') or '?'}）→ {a.get('target_selector') or '?'}")
            bad = []
            if a.get("warning"):
                bad.append(str(a["warning"]))
            samples = [x for x in a.get("samples", []) if isinstance(x, dict)]
            samples.sort(key=lambda x: _as_float(x.get("t")) if _as_float(x.get("t")) is not None else 0.0)
            if not samples:
                bad.append("没有可用的渲染采样")
            visible = [x for x in samples if x.get("visible")]
            if samples and not visible:
                bad.append("所有采样时刻标注或目标都不可见")
            hidden_at = [x.get("t") for x in samples if not x.get("visible")]
            if visible and hidden_at:
                bad.append("标注或目标在 " + "、".join(f"{t}s" for t in hidden_at) + " 不可见")
            kind = a.get("type")
            for sm in visible:
                rect, target = sm.get("annot"), sm.get("target")
                if kind in ("arrow", "pointer"):
                    tip = sm.get("tip")
                    if not isinstance(tip, dict) or not _point_in_rect(tip, target, A21_TIP_TOL):
                        bad.append(f"端点不在目标包围盒内（容差 {A21_TIP_TOL:g}px）")
                        break
                elif kind == "box":
                    if not _rect_contains(rect, target, A21_BOX_TOL):
                        bad.append("框没有包住目标")
                    if sm.get("peers"):
                        names = []
                        for p in sm["peers"]:
                            if isinstance(p, dict):
                                name = p.get("text") or p.get("selector")
                                if name and name not in names:
                                    names.append(name)
                            elif p and str(p) not in names:
                                names.append(str(p))
                        bad.append("框压到邻居文字：" + "、".join(names[:3]))
                elif kind == "fly":
                    final = visible[-1]
                    center = _center(final.get("annot"))
                    if not _point_in_rect(center, final.get("target"), A21_FLY_TOL):
                        bad.append("飞入元素的落点不在目标内")
                    if len(visible) >= 2:
                        c1, c2 = _center(visible[-2].get("annot")), _center(visible[-1].get("annot"))
                        if c1 and c2:
                            jump = ((c2["x"] - c1["x"]) ** 2 + (c2["y"] - c1["y"]) ** 2) ** 0.5
                            if jump > A21_JUMP_TOL:
                                bad.append(f"飞入元素最后两次采样仍移动 {jump:.1f}px > {A21_JUMP_TOL:g}px")
            seen, uniq = set(), []
            for x in bad:
                if x not in seen:
                    seen.add(x)
                    uniq.append(x)
            if uniq:
                issues.append(f"{label}：" + "；".join(uniq))
    return issues, count


def check_timeline(r, project):
    """A20/A21 from the single runtime timeline IR (materials/timeline.json)."""
    if not project:
        r.warn("A20", "没有项目目录，跳过时间线检查（先运行 vk timeline）")
        r.warn("A21", "没有项目目录，跳过标注检查（先运行 vk timeline）")
        return
    ir = timeline_ir.load_ir(project)
    if not ir:
        r.warn("A20", "没有 materials/timeline.json，跳过；先在项目目录运行 vk timeline")
        r.warn("A21", "没有 materials/timeline.json，跳过；先在项目目录运行 vk timeline")
        return
    try:
        current = timeline_ir.source_hash(project)
    except OSError:
        current = None
    if ir.get("source_hash") and current and current != ir["source_hash"]:
        r.warn("A20", "时间线 IR 已过期，跳过；重新运行 vk timeline")
        r.warn("A21", "时间线 IR 已过期，跳过；重新运行 vk timeline")
        return
    issues, min_dur, min_hold = pacing_issues(ir)
    if issues:
        extra = f"；最短镜头 {min_dur:.2f}s，最短末元素停留 {min_hold:.2f}s" if min_dur is not None and min_hold is not None else ""
        r.warn("A20", "；".join(issues) + extra)
    else:
        n = len(ir.get("scenes", []))
        r.ok("A20", f"{n} 幕均 ≥{A20_MIN_SCENE:.1f}s；末元素完全出现后最短停留 {min_hold:.2f}s ≥{A20_MIN_HOLD:.2f}s")
    ann_issues, count = annotation_issues(ir)
    if ann_issues:
        tail = "；联系表：materials/timeline-sheet.png" if (Path(project) / "materials/timeline-sheet.png").is_file() else "；联系表未生成（vk timeline）"
        r.warn("A21", "；".join(ann_issues) + tail)
    elif count:
        sheet = "；联系表：materials/timeline-sheet.png" if (Path(project) / "materials/timeline-sheet.png").is_file() else "；联系表未生成（vk timeline）"
        r.ok("A21", f"检查 {count} 个标注：箭头/指针端点在目标内，框包住目标且不压邻居，飞入落点稳定" + sheet)
    else:
        r.ok("A21", "没有 data-annot 标注对象；未检查（按 04 约定标注箭头/框/指针后检查）")


def avatar_full_range(project):
    """vk lipsync 写的 assets/avatar/avatar.json 里全屏出镜的起止（秒）。"""
    f = Path(project) / "assets/avatar/avatar.json" if project else None
    if not f or not f.exists():
        return []
    return [(c["t0"], c["t1"]) for c in json.loads(f.read_text(encoding="utf-8")).get("clips", {}).values() if c.get("mode") == "full"]


def outro_range(project):
    T = load_timing(project) if project else None
    s = next((s for s in (T or {}).get("scenes", []) if s["id"] == "outro"), None)
    return [(s["t0"], s["t0"] + s["dur"])] if s else []


def qa(video, project=None, final=False, size=None, fps=None, dur=None, ocr=True, against=None) -> Report:
    video = Path(video).resolve()
    proj = Path(project).resolve() if project else find_project(video.parent)
    cfg = load_series(proj)
    r = Report()
    if not video.exists():
        r.fail("A32", f"没有 {video}：上一步渲染多半失败了")
        return r
    pr = probe(video)
    if not check_spec(r, video, pr, cfg, size, fps, dur):
        return r
    if pr.get("has_audio"):
        sub = gate.check(video, proj)
        r.extend(sub)
        r.extend(lint.report(video, cfg["content_crop"], ocr=ocr, still=False, skip=outro_range(proj)))
        check_safe(r, video, pr, cfg, avatar_full_range(proj))
        check_motion(r, video, pr, cfg)
        check_narration(r, video, pr, proj)
        check_loudness(r, video, cfg, final)
    else:
        r.extend(lint.report(video, cfg["content_crop"], ocr=ocr, still=False))
        check_safe(r, video, pr, cfg, avatar_full_range(proj))
        check_motion(r, video, pr, cfg)
    check_handoff(r, video, proj)
    if against:
        check_rerender(r, video, pr, against)
    check_copy(r, proj)
    check_numbers(r, proj)
    check_transitions(r, proj, cfg)
    check_timeline(r, proj)
    check_source(r, proj)
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--project")
    ap.add_argument("--final", action="store_true", help="出片后的成片：响度不达标算不通过")
    ap.add_argument("--duration", help="时长区间，如 10-600")
    ap.add_argument("--size", help="声明画幅，如 1080x1440")
    ap.add_argument("--fps", type=float)
    ap.add_argument("--against", metavar="定稿.mp4", help="与定稿版逐帧比对（A33）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--problems", action="store_true", help="只列提醒和不通过")
    a = ap.parse_args()
    dur = tuple(float(x) for x in a.duration.split("-")) if a.duration else None
    size = tuple(int(x) for x in a.size.lower().split("x")) if a.size else None
    r = qa(a.video, a.project, a.final, size, a.fps, dur, not a.no_ocr, a.against)
    if a.json:
        print(json.dumps({"video": str(a.video), "bad": r.bad, "items": r.as_json()}, ensure_ascii=False, indent=1))
    else:
        r.show(a.problems)
    sys.exit(1 if r.bad else 0)


if __name__ == "__main__":
    main()
