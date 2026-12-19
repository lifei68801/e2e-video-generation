"""安全区：播放页界面会盖住画面的边缘，要看清的字、图、人像别放进去。06 A10。

三种来源，优先级从高到低：
  1. series.json 的 "safe_area": [x0, y0, x1, y1]（像素，按 canvas）——你在目标平台实测后填；
  2. 竖屏 9:16（宽高比 0.5–0.6）：1080×1920 基准的 (80, 250, 1000, 1480)。这组数来自对某个短视频平台播放页的实测，
     别的平台的界面不同，发到新平台前先截一张播放页对照；
  3. 其他画幅（如 3:4）：左右上各留 80px（按 1080 宽缩放），底部留 200px（作者栏、文案会压在那里）；1080×1440 即 (80, 80, 1000, 1240)。
纯色背景、氛围光可以铺满，只有「内容」压进去才算。
"""
from __future__ import annotations

import numpy as np

BASE_916 = (80, 250, 1000, 1480)   # 1080×1920


def area(w, h, cfg=None):
    if cfg:
        return tuple(int(v) for v in cfg)
    s = w / 1080
    if 0.5 <= w / h <= 0.6:
        x0, y0, x1, y1 = BASE_916
        return round(x0 * s), round(y0 * h / 1920), round(x1 * s), round(y1 * h / 1920)
    m = round(80 * s)
    return m, m, w - m, h - round(200 * s)


def bands(w, h, cfg=None):
    x0, y0, x1, y1 = area(w, h, cfg)
    return {"top": (0, 0, w, y0), "bottom": (0, y1, w, h), "left": (0, y0, x0, y1), "right": (x1, y0, w, y1)}


NAMES = {"top": "顶部", "bottom": "底部", "left": "左侧", "right": "右侧"}


def scan(rgb: np.ndarray, cfg=None, diff=48, scale=4):
    """rgb: (h, w, 3) uint8，原尺寸。返回 [(区域名, (x0,y0,x1,y1))]：压进遮挡区的内容。
    底色取整帧出现最多的颜色，深底浅底都能用；淡淡的氛围光差不到 48，不算内容。"""
    h, w, _ = rgb.shape
    small = rgb[::scale, ::scale].astype(np.int16)
    sh, sw, _ = small.shape
    q = (small >> 4)
    keys = (q[..., 0] * 256 + q[..., 1] * 16 + q[..., 2]).ravel()
    k = np.bincount(keys).argmax()
    bg = np.array([(k >> 8) * 16 + 8, ((k >> 4) & 15) * 16 + 8, (k & 15) * 16 + 8])
    mask = (np.abs(small - bg).max(axis=2) > diff)
    out = []
    for name, (bx0, by0, bx1, by1) in bands(w, h, cfg).items():
        sub = mask[by0 // scale: (by1 + scale - 1) // scale, bx0 // scale: (bx1 + scale - 1) // scale]
        n = int(sub.sum())
        if n >= max(12, sub.size * 0.002):
            ys, xs = np.nonzero(sub)
            out.append((name, ((xs.min() + bx0 // scale) * scale, (ys.min() + by0 // scale) * scale,
                               (xs.max() + 1 + bx0 // scale) * scale, (ys.max() + 1 + by0 // scale) * scale)))
    return out


def describe(issues):
    return "；".join(f"{NAMES[n]}有内容（x {b[0]}–{b[2]}, y {b[1]}–{b[3]}）" for n, b in issues)
