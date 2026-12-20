"""配乐混音和响度测量（从作者原来的渲染脚本里只抽出出片要用的几个函数）。

mix_bgm(voice_wav, bgm, out_wav, drop_at=None)：
  - 配乐不够长就循环主体段（2 秒交叉淡化），末尾 2.5 秒淡出；
  - 人声处自动压低：空隙时配乐增益 0.42，人声时约 0.12（按人声包络平滑）；
  - drop_at：给了就把配乐里的「重拍」（find_drop 在约 drop_at 秒附近找能量突增处）对齐到成片 0.3 秒；
    不给就从配乐开头放。
measure(video)：ebur128 响度（I、LRA、真峰值）。
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

from common import read_audio

SR = 48000


def find_drop(bgm_path, approx=15.0):
    """在 approx 秒附近找配乐里能量突增 12 dB 以上的位置；找不到就返回 approx。"""
    m = read_audio(bgm_path, SR)
    hop = SR // 100
    e = 20 * np.log10(np.sqrt(np.convolve(m ** 2, np.ones(hop * 4) / (hop * 4), "same")[::hop]) + 1e-6)
    lo, hi = max(0, int((approx - 4) * 100)), int((approx - 1) * 100)
    if hi <= lo or len(e) < int((approx + 4) * 100):
        return approx
    base = np.median(e[lo:hi])
    for i in range(hi, min(len(e), int((approx + 4) * 100))):
        if e[i] > base + 12:
            return i / 100
    return approx


def mix_bgm(voice_wav, bgm, out_wav, drop_at=None):
    voice = read_audio(voice_wav, SR)
    n = len(voice)
    music = np.zeros(n, np.float32)
    if bgm:
        src = read_audio(bgm, SR)
        if drop_at is not None:
            off = int((find_drop(bgm, drop_at) - 0.3) * SR)       # 把重拍放到 0.3 秒
            m = src[max(0, off):] if off >= 0 else np.concatenate([np.zeros(-off, np.float32), src])
            body_from = int(find_drop(bgm, drop_at) * SR)
        else:
            m, body_from = src.copy(), 0
        xf = int(2 * SR)
        e = np.sqrt(np.convolve(src ** 2, np.ones(SR) / SR, "same"))
        loud = np.nonzero(e > 0.01)[0]
        end = int(loud[-1]) - SR if len(loud) else len(src)       # 跳过配乐末尾的静默 / 突然收尾
        body = src[body_from:max(body_from + xf * 2, end)]
        m = m[:max(xf * 2, len(m) - (len(src) - end))] if len(src) > end else m
        while len(m) < n and len(body) > 2 * xf:                    # 比成片短：循环主体段，交叉淡化
            r = np.linspace(0, 1, xf, dtype=np.float32)
            m = np.concatenate([m[:-xf], m[-xf:] * (1 - r) + body[:xf] * r, body[xf:]])
        L = min(n, len(m))
        music[:L] = m[:L]
        fade = min(n, int(2.5 * SR))
        music[n - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    hop = SR // 100
    env = np.sqrt(np.convolve(voice ** 2, np.ones(hop * 3) / (hop * 3), "same"))
    act = (env > 0.01).astype(np.float32)
    ds = act[::48]
    gs = np.empty_like(ds)
    cur = 0.0
    for i, v in enumerate(ds):                                      # 1 kHz 上做快起慢放的平滑，再展开回去
        cur += (v - cur) * (0.6 if v > cur else 0.06)
        gs[i] = cur
    g = np.repeat(gs, 48)[:n]
    if len(g) < n:
        g = np.pad(g, (0, n - len(g)), "edge")
    out = voice + music * (0.42 - 0.30 * g)
    out = out / max(1.0, np.abs(out).max() / 0.98)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((out * 32767).astype(np.int16).tobytes())
    return music, voice


def measure(video):
    """(I LUFS, LRA, 真峰值 dBTP)；没有音轨返回 None。"""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    i = err.rfind("Summary")
    if i < 0:
        return None
    s = err[i:]
    try:
        g = lambda k: float(s.split(k)[1].split()[0])
        return g("I:"), g("LRA:"), g("Peak:")
    except (IndexError, ValueError):
        return None


def sample_peak_db(video):
    a = read_audio(video, 16000)
    return 20 * np.log10(np.abs(a).max() + 1e-9) if len(a) else -120.0
