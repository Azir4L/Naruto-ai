# -*- coding: utf-8 -*-
"""按颜色找大块连通控件，输出 bbox + 中心点（设备坐标），供 tap 使用。

用法:
  py -u find_btn.py <png> [mode]
mode:
  blue   蓝色按钮（b-r>30 & b-g>30）
  gold   金色/黄色（r>150 & g>120 & b<100）
  white  亮白块（min(r,g,b)>200）
默认 blue。输出按面积排序前 20 个连通块。
"""
import sys

import numpy as np
from PIL import Image


def components(mask, min_px=400):
    """简易 4 连通标记，返回 [(area, x0, y0, x1, y1)]。"""
    H, W = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    ys, xs = np.where(mask)
    for sy, sx in zip(ys, xs):
        if seen[sy, sx]:
            continue
        stack = [(sy, sx)]
        seen[sy, sx] = True
        minx = maxx = sx
        miny = maxy = sy
        area = 0
        while stack:
            cy, cx = stack.pop()
            area += 1
            if cx < minx:
                minx = cx
            if cx > maxx:
                maxx = cx
            if cy < miny:
                miny = cy
            if cy > maxy:
                maxy = cy
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        if area >= min_px:
            out.append((area, minx, miny, maxx, maxy))
    out.sort(reverse=True)
    return out


def main():
    p = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "blue"
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    if mode == "blue":
        mask = (b - r > 30) & (b - g > 30)
    elif mode == "gold":
        mask = (r > 150) & (g > 120) & (b < 110)
    elif mode == "white":
        mask = (np.minimum(np.minimum(r, g), b) > 200)
    else:
        raise SystemExit("mode: blue|gold|white")
    print(f"{p} {mode} mask px={int(mask.sum())}  size={W}x{H}")
    comps = components(mask)
    for area, x0, y0, x1, y1 in comps[:20]:
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        print(f"  area={area:7d} bbox=({x0},{y0})-({x1},{y1}) "
              f"w={x1 - x0 + 1:4d} h={y1 - y0 + 1:4d} center=({cx},{cy})")
    print("total comps", len(comps))


if __name__ == "__main__":
    main()
