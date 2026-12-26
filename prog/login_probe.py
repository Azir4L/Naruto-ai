# -*- coding: utf-8 -*-
"""判定当前是否停在「游戏登录页」：找那排蓝色「与好友玩」按钮。

判据（2560x1440 基准，自动按比例缩放）：
  - 蓝色掩码 (b-r>25)&(b-g>25)
  - 在 y∈[0.70,0.85] 行带内做列投影，找 x 方向连通段，宽度>0.03W
  - 段数 >= 2 且各段中心 y 接近 → 判为登录页

输出还会给出每段 bbox 与中心（设备坐标，可直接 input tap）。
用法: py -u login_probe.py <png>
"""
import sys

import numpy as np
from PIL import Image


def segments(cols):
    segs, run = [], None
    for x in range(len(cols)):
        if cols[x] and run is None:
            run = x
        elif not cols[x] and run is not None:
            segs.append((run, x - 1))
            run = None
    if run is not None:
        segs.append((run, len(cols) - 1))
    return segs


def main():
    p = sys.argv[1]
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    blue = (b - r > 25) & (b - g > 25)
    print(f"{p} size={W}x{H} blue_px={int(blue.sum())}")

    y0, y1 = int(0.68 * H), int(0.86 * H)
    band = blue[y0:y1]
    colsum = band.sum(axis=0)
    cols = colsum > max(3, (y1 - y0) // 60)
    segs = [s for s in segments(cols) if s[1] - s[0] > int(0.02 * W)]
    print(f"band y={y0}..{y1} segs={len(segs)}")
    wide = 0
    for a0, z0 in segs:
        sub = band[:, a0:z0 + 1]
        ys = np.where(sub.any(axis=1))[0]
        yy0, yy1 = y0 + int(ys.min()), y0 + int(ys.max())
        wpx = z0 - a0 + 1
        if wpx > int(0.04 * W):
            wide += 1
        print(f"  x={a0:5d}..{z0:5d} w={wpx:5d} y={yy0:4d}..{yy1:4d} "
              f"center=({(a0 + z0) // 2},{(yy0 + yy1) // 2}) px={int(sub.sum())}")
    verdict = "LOGIN_PAGE" if wide >= 2 else "NOT_LOGIN_PAGE"
    print("verdict:", verdict, f"(wide_segs={wide})")


if __name__ == "__main__":
    main()
