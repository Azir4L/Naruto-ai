# -*- coding: utf-8 -*-
"""把整帧下半部按颜色分成若干掩码，全部连通块（不过滤长宽比）打出来。

用途：在没有视觉的情况下，从像素统计里反推 UI 有哪些可点的色块。
用法: py -u blobs.py <png> [y_ratio=0.55] [min_area=400]
"""
import sys

import cv2
import numpy as np
from PIL import Image

MASKS = {
    "WHITE": lambda r, g, b, s, l: (l > 150) & (s < 40),
    "GREEN": lambda r, g, b, s, l: (g - r > 20) & (g - b > 10) & (s > 40),
    "BLUE": lambda r, g, b, s, l: (b - r > 40) & (b - g > 20),
    "CYAN": lambda r, g, b, s, l: (b - r > 30) & (g - r > 30) & (abs(g - b) < 40),
    "GOLD": lambda r, g, b, s, l: (r - b > 40) & (g - b > 25) & (r > 120),
    "RED": lambda r, g, b, s, l: (r - g > 40) & (r - b > 40) & (r > 100),
}


def main():
    p = sys.argv[1]
    yrat = float(sys.argv[2]) if len(sys.argv) > 2 else 0.55
    amin = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    s = a.max(axis=2) - a.min(axis=2)
    l = a.mean(axis=2)
    y0 = int(yrat * H)
    print(f"{p} {W}x{H} y>={y0} min_area={amin}")
    for name, fn in MASKS.items():
        m = np.zeros((H, W), bool)
        m[y0:] = fn(r[y0:], g[y0:], b[y0:], s[y0:], l[y0:])
        n, lab, st, ce = cv2.connectedComponentsWithStats(m.astype(np.uint8) * 255, 8)
        rows = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if area >= amin:
                rows.append((area, x, y, w, h))
        rows.sort(reverse=True)
        print(f"\n[{name}] {len(rows)} comps")
        for area, x, y, w, h in rows[:10]:
            fill = area / float(w * h)
            print(f"  area={area:7d} bbox=({x},{y})-({x + w - 1},{y + h - 1}) "
                  f"{w}x{h} fill={fill:.2f} center=({x + w // 2},{y + h // 2})")


if __name__ == "__main__":
    main()
