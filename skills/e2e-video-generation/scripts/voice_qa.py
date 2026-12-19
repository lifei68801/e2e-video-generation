#!/usr/bin/env python3
"""配音合格线：量口播节奏，给 AI 配音定标和验收。

    vk voice-qa <人声成片.mp4|wav> [--project 项目]          验收：按合格线查配音（只量干净人声，不能有配乐）
    vk voice-qa ref <参考音频> --asr <转写.json> [--from 60 --to 480]
                                                            量一位参考主播：输出同一套指标，和一份可抄进 series.json 的合格线

六项指标（「字」按念出来的音节算：汉字 1；英文单词按元音估；全大写缩写按字母；数字按中文读法）：

| 指标 | 默认合格线 | 怎么量 |
|---|---|---|
| 嘴上语速 | 6.0–6.5 音节/秒 | 音节数 ÷ 发声时长（去首尾静音，扣掉 0.15 秒以上的停顿） |
| 每句快慢波动 | CV ≤ 0.15 | 每句（≥ 8 音节）嘴上语速的变异系数 |
| 小顿 | ≤ 8 次/分 | 句内 0.15–0.3 秒的停顿 |
| 句末停 | 中位数 0.6–0.8 秒 | 同一幕相邻两句：前句最后发声 → 后句开口 |
| 句内停 | 中位数 0.3–0.45 秒 | 句内 0.15 秒以上停顿的中位数（基本都在逗号处） |
| 音调起伏 | 只报数 | 音高的半音标准差；越大越有起伏 |

默认值的依据：知识区头部口播实测（嘴上 6.4–6.6 音节/秒，句末约 0.7 秒、逗号约 0.4 秒，小顿约 7 次/分），
数据验证过。要换成你自己选的参考主播：跑 `vk voice-qa ref`，把输出的 "voice_qa" 抄进 series.json。

ref 模式的转写文件用 whisper 的 verbose_json（带 segments，最好也带 words），OpenAI 接口或本地 whisper 都行；
参考视频一般带配乐，停顿按「最安静 10% 帧 + 12 dB」判定。只量自己有权使用的素材，量完删掉原音频。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import find_project, load_series  # noqa: E402

SR = 16000
DEFAULT = {"rate": [6.0, 6.5], "cv": 0.15, "small_per_min": 8, "end_pause": [0.6, 0.8], "comma_pause": [0.3, 0.45]}


# ---------- 音节 ----------
def _num_syl(x: str) -> int:
    if "." in x:
        a, b = x.split(".", 1)
        return _num_syl(a) + 1 + len(b)                     # 5.4 → 五点四
    if len(x) >= 5 or x.startswith("0"):
        return len(x)                                       # 长串、编号逐位念
    return {1: 1, 2: 2, 3: 4, 4: 6}.get(len(x), len(x))     # 750 → 七百五十 4（近似）


def _en_syl(w: str) -> int:
    if w.isupper() and len(w) <= 5:
        return sum(3 if c == "W" else 1 for c in w)          # GPT、AI 按字母念
    v = re.findall(r"[aeiouy]+", w.lower())
    return max(1, len(v) - (1 if w.lower().endswith("e") and len(v) > 1 else 0))


def count(t: str) -> int:
    """念出来的音节数。纯中文时等于字数；英文、数字多的句子不再被低估。"""
    t = re.sub(r"<#[\d.]+#>", "", t)
    return (len(re.findall(r"[一-鿿]", t)) + sum(_en_syl(w) for w in re.findall(r"[A-Za-z]+", t))
            + sum(_num_syl(x) for x in re.findall(r"\d+(?:\.\d+)?", t)))


# ---------- 音频 ----------
def load(p, sr=SR):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(float) / 32768


def frame_db(a, sr=SR):
    h = sr // 100
    n = len(a) // h
    return 20 * np.log10(np.sqrt((a[:n * h].reshape(n, h) ** 2).mean(1)) + 1e-9)


def voiced_mask(a, sr=SR):
    """10 ms 一帧；比本段最响处低 35 dB 以内算发声（干净人声用）。"""
    e = frame_db(a, sr)
    return e > e.max() - 35


def silences(mask):
    """mask 里的静音段 [(起帧, 帧数)]，不含首尾；以及首、尾发声帧。"""
    idx = np.where(mask)[0]
    if not len(idx):
        return [], None, None
    a0, a1 = idx[0], idx[-1]
    out, i = [], a0
    while i <= a1:
        if not mask[i]:
            j = i
            while j <= a1 and not mask[j]:
                j += 1
            out.append((i, j - i))
            i = j
        else:
            i += 1
    return out, a0, a1 + 1


def voiced_seconds(a, sr=SR):
    sil, s0, s1 = silences(voiced_mask(a, sr))
    if s0 is None:
        return 0.0
    return (s1 - s0) / 100 - sum(d for _, d in sil if d >= 15) / 100


def edges(path):
    """单句音频首尾静音（秒）。"""
    m = voiced_mask(load(path))
    idx = np.where(m)[0]
    if not len(idx):
        return 0.0, 0.0
    return idx[0] / 100, (len(m) - idx[-1] - 1) / 100


def stretch_pauses(a, sr, lo=0.15, hi=0.3, to=0.35):
    """句内 lo–hi 秒的停顿在中间补静音，延长到 to 秒。只加长原有停顿，不新造。"""
    h = sr // 100
    sil, _, _ = silences(voiced_mask(a, sr))
    out, last = [], 0
    for st, d in sil:
        if lo * 100 <= d < hi * 100:
            mid = (st + d // 2) * h
            out += [a[last:mid], np.zeros(int((to - d / 100) * sr))]
            last = mid
    out.append(a[last:])
    return np.concatenate(out)


def pitch_range(a, sr=SR):
    N, h, o = 640, 320, []
    for i in range(0, len(a) - N, h):
        x = a[i:i + N]
        if np.sqrt((x ** 2).mean()) < 0.01:
            continue
        x = x - x.mean()
        c = np.correlate(x, x, "full")[N - 1:]
        lo, hi = sr // 300, sr // 70
        k = lo + np.argmax(c[lo:hi])
        if c[k] / c[0] > 0.5:
            o.append(sr / k)
    if not o:
        return 0.0, 0.0
    o = np.array(o)
    return float(np.median(o)), float(np.std(12 * np.log2(o / np.median(o))))


# ---------- 验收：自己的配音 ----------
def measure(audio, timing: dict) -> dict:
    a = load(audio)
    L = timing["lines"]
    per, inner, ends = [], [], []
    syl = voiced = span = 0.0
    prev = None
    for l in L:
        lo = max(0, int(l["t"] * 100))
        hi = min(len(a) // 160, int(l["end"] * 100) + 1)
        if hi <= lo:
            continue
        sil, s0, s1 = silences(voiced_mask(a[lo * 160:hi * 160]))
        if s0 is None:
            continue
        p = [d / 100 for _, d in sil if d >= 15]
        c = count(l["text"])
        v = (s1 - s0) / 100 - sum(p)
        syl += c
        voiced += v
        inner += p
        span += (s1 - s0) / 100
        if c >= 8 and v > 0.5:
            per.append(c / v)
        if prev and prev[0] == l["scene"]:
            ends.append((lo + s0 - prev[1]) / 100)
        prev = (l["scene"], lo + s1)
    per, inner = np.array(per), np.array(inner)
    f0, f0sd = pitch_range(a)
    return {"rate": syl / voiced if voiced else 0.0, "cv": float(per.std() / per.mean()) if len(per) > 1 else 0.0,
            "small_per_min": float(((inner >= 0.15) & (inner < 0.3)).sum() / span * 60) if span else 0.0,
            "end_pause": float(np.median(ends)) if ends else None,
            "comma_pause": float(np.median(inner)) if len(inner) else None, "f0": f0, "f0_semitones": f0sd}


def report(r: dict, lines: dict | None = None):
    th = {**DEFAULT, **(lines or {})}
    ok, out = True, []

    def row(name, val, good, rule):
        nonlocal ok
        ok &= good
        out.append(f"{'✓' if good else '✗'} {name}：{val}（合格线 {rule}）")

    lo, hi = th["rate"]
    row("嘴上语速", f"{r['rate']:.2f} 音节/秒", lo <= r["rate"] <= hi, f"{lo}–{hi}")
    row("每句快慢波动", f"CV {r['cv']:.2f}", r["cv"] <= th["cv"], f"≤ {th['cv']}")
    row("小顿", f"{r['small_per_min']:.1f} 次/分", r["small_per_min"] <= th["small_per_min"], f"≤ {th['small_per_min']}")
    if r["end_pause"] is not None:
        lo, hi = th["end_pause"]
        row("句末停", f"{r['end_pause']:.2f} 秒", lo <= r["end_pause"] <= hi, f"{lo}–{hi} 秒")
    if r["comma_pause"] is not None:
        lo, hi = th["comma_pause"]
        row("句内停", f"{r['comma_pause']:.2f} 秒", lo <= r["comma_pause"] <= hi, f"{lo}–{hi} 秒")
    out.append(f"· 音调起伏：{r['f0_semitones']:.1f} 半音（只报数）")
    return ok, out


# ---------- 参考主播 ----------
def measure_ref(audio, asr: dict, t_from=None, t_to=None) -> dict:
    a = load(audio)
    if t_from is not None or t_to is not None:
        a = a[int((t_from or 0) * SR):int(t_to * SR) if t_to else None]
    off = t_from or 0.0
    segs = [s for s in asr["segments"] if (t_from is None or s["start"] >= t_from) and (t_to is None or s["end"] <= t_to)]
    e = frame_db(a)
    q = e < np.percentile(e, 10) + 12                       # 带配乐：按相对阈值认停顿
    sil, s0, s1 = silences(~q)
    span = (s1 - s0) / 100
    P = [(st / 100 + off, d / 100) for st, d in sil if d >= 15]
    dur = np.array([d for _, d in P])
    syl = sum(count(s["text"]) for s in segs)
    sent = np.array([count(s["text"]) / (s["end"] - s["start"]) for s in segs if count(s["text"]) >= 8 and s["end"] > s["start"]])
    ends, commas = [], []
    for t, d in P:
        near = [s for s in segs if t - 0.6 <= s["end"] <= t + 0.3]
        if near:
            (ends if near[-1]["text"].strip()[-1:] in "。？！?!" else commas).append(d)
    f0, f0sd = pitch_range(a)
    return {"rate": syl / (span - dur.sum()), "avg_rate": syl / span, "cv": float(sent.std() / sent.mean()) if len(sent) > 1 else 0.0,
            "small_per_min": float((dur < 0.3).sum() / span * 60), "pause_ratio": float(dur.sum() / span),
            "end_pause": float(np.median(ends)) if ends else None, "comma_pause": float(np.median(commas)) if commas else None,
            "f0": f0, "f0_semitones": f0sd}


def suggest(r: dict) -> dict:
    s = {"rate": [round(r["rate"] * 0.93, 1), round(r["rate"] * 1.0, 1)], "cv": round(max(0.1, r["cv"] + 0.02), 2),
         "small_per_min": int(round(r["small_per_min"] + 1))}
    if r["end_pause"]:
        s["end_pause"] = [round(r["end_pause"] - 0.1, 2), round(r["end_pause"] + 0.1, 2)]
    if r["comma_pause"]:
        s["comma_pause"] = [round(r["comma_pause"] - 0.08, 2), round(r["comma_pause"] + 0.05, 2)]
    return s


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "ref":
        ap = argparse.ArgumentParser(prog="vk voice-qa ref")
        ap.add_argument("audio"); ap.add_argument("--asr", required=True, help="whisper verbose_json（带 segments）")
        ap.add_argument("--from", dest="t_from", type=float); ap.add_argument("--to", dest="t_to", type=float)
        a = ap.parse_args(sys.argv[2:])
        r = measure_ref(a.audio, json.loads(Path(a.asr).read_text(encoding="utf-8")), a.t_from, a.t_to)
        print(f"嘴上语速 {r['rate']:.2f} 音节/秒（平均 {r['avg_rate']:.2f}）· 每句波动 CV {r['cv']:.2f} · 小顿 {r['small_per_min']:.1f} 次/分 · "
              f"停顿占 {r['pause_ratio']:.0%} · 句末停 {r['end_pause'] or 0:.2f} 秒 · 逗号停 {r['comma_pause'] or 0:.2f} 秒 · "
              f"音调起伏 {r['f0_semitones']:.1f} 半音")
        print("抄进 series.json：")
        print(json.dumps({"voice_qa": suggest(r)}, ensure_ascii=False))
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", help="人声成片（没有配乐）")
    ap.add_argument("--project")
    a = ap.parse_args()
    src = Path(a.audio).resolve()
    proj = Path(a.project).resolve() if a.project else find_project(src.parent)
    if not proj:
        sys.exit("找不到画面项目（要有 materials/timing.json）；用 --project 指定")
    timing = json.loads((proj / "materials/timing.json").read_text(encoding="utf-8"))
    ok, rows = report(measure(src, timing), load_series(proj).get("voice_qa"))
    print("\n".join(rows))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
