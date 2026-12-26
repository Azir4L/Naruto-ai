#!/usr/bin/env python
"""
find_touch_dot.py / find_buttons.py —— HUD 锚点测量工具集

本文件聚焦「找技能按钮圆环中心」：
游戏按钮是白色/灰色圆环 + 彩色内容，环的亮度显著高于周围地面。
用连通域找出所有近似为圆的环，按半径排序，输出中心与半径。

  py find_buttons.py ../.cap/m0.png
  py find_buttons.py ../.cap/m0.png --json
"""
import json
import sys

import numpy as np
from PIL import Image

# 只在这些区域找（landscape 逻辑坐标）
ROI = dict(x0=1600, x1=2560, y0=820, y1=1440)


def components(mask):
    """两遍扫描的连通域标记，返回 [(area, cx, cy, x0,x1,y0,y1)]"""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    parent = [0]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    nxt = 1
    for y in range(h):
        row = mask[y]
        for x in np.nonzero(row)[0]:
            up = labels[y - 1, x] if y > 0 else 0
            lf = labels[y, x - 1] if x > 0 else 0
            if up and lf:
                labels[y, x] = min(up, lf)
                union(up, lf)
            elif up or lf:
                labels[y, x] = up or lf
            else:
                labels[y, x] = nxt
                parent.append(nxt)
                nxt += 1

    out = {}
    ys, xs = np.nonzero(labels)
    for y, x in zip(ys, xs):
        r = find(labels[y, x])
        d = out.setdefault(r, [0, 0, 0, x, x, y, y])
        d[0] += 1
        d[1] += x
        d[2] += y
        d[3] = min(d[3], x); d[4] = max(d[4], x)
        d[5] = min(d[5], y); d[6] = max(d[6], y)

    res = []
    for r, (area, sx_, sy_, x0, x1, y0, y1) in out.items():
        res.append((area, sx_ / area, sy_ / area, x0, x1, y0, y1))
    return res


def main():
    path = sys.argv[1]
    arr = np.array(Image.open(path).convert("RGB"), dtype=np.int16)
    h, w = arr.shape[:2]
    sx_, sy_ = w / 2560.0, h / 1440.0

    x0, x1 = int(ROI["x0"] * sx_), min(w, int(ROI["x1"] * sx_))
    y0, y1 = int(ROI["y0"] * sy_), min(h, int(ROI["y1"] * sy_))
    sub = arr[y0:y1, x0:x1]

    # 缩小 4 倍加速
    sub = sub[::2, ::2]
    mx, mn = sub.max(axis=2), sub.min(axis=2)
    lum = sub.mean(axis=2)
    # 环是近白（低饱和 + 高亮），或深灰描边
    ring = ((mx - mn < 40) & (lum > 195)) | ((mx - mn < 45) & (lum > 150) & (lum < 190))

    comps = components(ring)
    circles = []
    for area, cx, cy, bx0, bx1, by0, by1 in comps:
        bw, bh = bx1 - bx0 + 1, by1 - by0 + 1
        if bw < 20 or bh < 20 or bw > 240 or bh > 240:
            continue
        ar = bw / bh
        if not (0.6 < ar < 1.7):
            continue
        fill = area / float(bw * bh)
        if not (0.06 < fill < 0.65):
            continue
        gx = cx * 2 + x0
        gy = cy * 2 + y0
        circles.append(dict(cx=round(gx, 1), cy=round(gy, 1),
                            r=round((bw + bh) * 2 / 4.0, 1),
                            area=area, fill=round(fill, 3)))

    circles.sort(key=lambda c: -c["r"])
    if "--json" in sys.argv:
        print(json.dumps(circles, ensure_ascii=False))
    else:
        print(f"size={w}x{h}  roi=({x0},{y0})-({x1},{y1})  candidates={len(circles)}")
        for c in circles[:14]:
            print(f"  center=({c['cx']:7.1f},{c['cy']:7.1f})  r={c['r']:5.1f}  fill={c['fill']:.2f}  area={c['area']}")


if __name__ == "__main__":
    main()
