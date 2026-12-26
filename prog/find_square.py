# -*- coding: utf-8 -*-
"""在指定框内找「小方块」（协议复选框候选）：近白/浅灰、宽高 16~56、近似方形。

用法: py -u find_square.py <png> <x0> <y0> <x1> <y1>
"""
import sys

import cv2
import numpy as np
from PIL import Image


def main():
    p = sys.argv[1]
    x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    x0, x1 = max(0, x0), min(W, x1)
    y0, y1 = max(0, y0), min(H, y1)
    sub = a[y0:y1, x0:x1]
    r, g, b = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    s = sub.max(axis=2) - sub.min(axis=2)
    l = sub.mean(axis=2)
    print(f"{p} box=({x0},{y0})-({x1},{y1}) {x1 - x0}x{y1 - y0}")
    for name, m in (
        ("BRIGHT", (l > 120) & (s < 60)),
        ("MID", (l > 70) & (l <= 120) & (s < 60)),
    ):
        n, lab, st, ce = cv2.connectedComponentsWithStats(m.astype(np.uint8) * 255, 8)
        rows = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if 14 <= w <= 60 and 14 <= h <= 60 and abs(w - h) <= 16 and area > 150:
                rows.append((area, x + x0, y + y0, w, h))
        rows.sort(reverse=True)
        print(f"[{name}] squares={len(rows)}")
        for area, x, y, w, h in rows[:10]:
            print(f"  area={area:5d} bbox=({x},{y})-({x + w - 1},{y + h - 1}) "
                  f"{w}x{h} center=({x + w // 2},{y + h // 2})")


if __name__ == "__main__":
    main()
