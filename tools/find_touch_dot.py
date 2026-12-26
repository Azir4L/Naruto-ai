#!/usr/bin/env python
"""
find_touch_dot.py — 从两帧截图里找出"触摸指示白点"的位置

Android 打开「显示点按操作反馈」后，按住屏幕会在落点画一个白色实心圆。
拿「按住」和「没按住」两帧做差，取亮度差最大的连通区域质心，
就是该面板坐标在显示坐标系里的位置。

  py find_touch_dot.py base.png held.png
  py find_touch_dot.py base.png held.png --json
"""
import json
import sys

import numpy as np
from PIL import Image


def load(path):
    im = Image.open(path).convert("RGB")
    return np.array(im, dtype=np.int16), im.size


def main():
    base_p, held_p = sys.argv[1], sys.argv[2]
    a, size = load(base_p)
    b, _ = load(held_p)
    h, w = a.shape[:2]

    # 白点：亮度高、三通道接近
    lum_b = b.mean(axis=2)
    lum_a = a.mean(axis=2)
    white = (lum_b > 235) & (np.abs(b[:, :, 0] - b[:, :, 1]) < 18) & (np.abs(b[:, :, 1] - b[:, :, 2]) < 18)
    diff = np.abs(lum_b - lum_a)

    # 只在"新出现的白点"里找
    cand = white & (diff > 40)
    ys, xs = np.nonzero(cand)
    out = {"size": [w, h], "candidates": int(len(xs))}
    if len(xs) == 0:
        print(json.dumps(out) if "--json" in sys.argv else "no bright candidate found")
        return

    # 取最大密度的 64x64 窗口
    best = None
    for i in range(0, len(xs), max(1, len(xs) // 4000)):
        x, y = int(xs[i]), int(ys[i])
        x0, x1 = max(0, x - 32), min(w, x + 32)
        y0, y1 = max(0, y - 32), min(h, y + 32)
        cnt = int(cand[y0:y1, x0:x1].sum())
        if best is None or cnt > best[0]:
            best = (cnt, x0, x1, y0, y1)
    cnt, x0, x1, y0, y1 = best
    sub = cand[y0:y1, x0:x1]
    sy, sx = np.nonzero(sub)
    cx = float(sx.mean()) + x0
    cy = float(sy.mean()) + y0
    out.update({"dot": [round(cx, 1), round(cy, 1)], "window_px": cnt,
                "display_norm": [round(cx / w, 4), round(cy / h, 4)]})

    if "--json" in sys.argv:
        print(json.dumps(out))
    else:
        print(f"size={w}x{h}")
        print(f"dot  display=({cx:.1f},{cy:.1f})  window_hits={cnt}")
        print(f"norm=({cx/w:.4f},{cy/h:.4f})")


if __name__ == "__main__":
    main()
