# -*- coding: utf-8 -*-
"""找「亮色横条」——登录页按钮排是若干个白色/浅色圆角矩形，
在行方向上表现为连续的高亮像素带。输出每条的 y 范围、x 范围、中心。

用法: py -u hbars.py <png> [y_from_ratio] [y_to_ratio]
"""
import sys

import numpy as np
from PIL import Image


def main():
    p = sys.argv[1]
    r0 = float(sys.argv[2]) if len(sys.argv) > 2 else 0.60
    r1 = float(sys.argv[3]) if len(sys.argv) > 3 else 1.00
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    lum = a.mean(axis=2)
    sat = mx - mn
    bright = (lum > 105) & (sat < 130)

    y0, y1 = int(r0 * H), int(r1 * H)
    prof = bright[y0:y1].sum(axis=1)
    thr = max(20, int(0.010 * W))
    print(f"{p} {W}x{H} y-range {y0}..{y1} thr={thr}")
    runs, s = [], None
    for i, v in enumerate(prof):
        if v >= thr and s is None:
            s = i
        elif v < thr and s is not None:
            runs.append((y0 + s, y0 + i - 1))
            s = None
    if s is not None:
        runs.append((y0 + s, y1 - 1))
    print(f"rows_runs={len(runs)}")
    for ya, yb in runs:
        if yb - ya < 6:
            continue
        band = bright[ya:yb + 1]
        cols = band.sum(axis=0) > max(2, (yb - ya) // 3)
        xs = np.where(cols)[0]
        if len(xs) < 20:
            continue
        # 按 x 拆段
        segs, ss = [], xs[0]
        for k in range(1, len(xs)):
            if xs[k] - xs[k - 1] > 25:
                segs.append((ss, xs[k - 1]))
                ss = xs[k]
        segs.append((ss, xs[-1]))
        segs = [g for g in segs if g[1] - g[0] > int(0.03 * W)]
        print(f"  y={ya:4d}..{yb:4d} h={yb - ya + 1:3d} segs={len(segs)}")
        for xa, xb in segs:
            print(f"     x={xa:4d}..{xb:4d} w={xb - xa + 1:4d} center=({(xa + xb) // 2},{(ya + yb) // 2})")


if __name__ == "__main__":
    main()
