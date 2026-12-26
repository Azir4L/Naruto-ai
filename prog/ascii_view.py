# -*- coding: utf-8 -*-
"""把 PNG 的指定区域渲染成 ASCII 灰度图，用来在没有视觉能力时"看"版面。

用法:
  py -u ascii_view.py <png> [x0 y0 x1 y1] [cols]
坐标是原图像素；省略区域则整图。cols 默认 110（行数按字符宽高比 2:1 自动算）。
字符表按亮度从暗到亮：' .:-=+*#%@'
"""
import sys

import numpy as np
from PIL import Image

CHARS = " .:-=+*#%@"


def render(path, box=None, cols=110):
    im = Image.open(path).convert("RGB")
    W, H = im.size
    if box:
        x0, y0, x1, y1 = box
    else:
        x0, y0, x1, y1 = 0, 0, W, H
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    crop = im.crop((x0, y0, x1, y1))
    cw, ch = crop.size
    rows = max(1, int(cols * ch / cw / 2.05))
    small = crop.resize((cols, rows), Image.BILINEAR)
    a = np.asarray(small).astype(float)
    g = a.mean(axis=2)
    lo, hi = float(g.min()), float(g.max())
    if hi - lo < 1:
        hi = lo + 1
    idx = ((g - lo) / (hi - lo) * (len(CHARS) - 1)).round().astype(int)
    print(f"# {path} box=({x0},{y0})-({x1},{y1}) crop={cw}x{ch} grid={cols}x{rows} "
          f"lum {lo:.0f}..{hi:.0f}")
    print("    " + "".join(str((x0 + cw * i // cols) // 100 % 10) for i in range(cols)))
    for r in range(rows):
        y = y0 + ch * r // rows
        line = "".join(CHARS[idx[r, c]] for c in range(cols))
        print(f"{y:4d}{line}")
    return a


if __name__ == "__main__":
    p = sys.argv[1]
    if len(sys.argv) >= 6:
        box = tuple(int(v) for v in sys.argv[2:6])
    else:
        box = None
    cols = int(sys.argv[6]) if len(sys.argv) >= 7 else 110
    render(p, box, cols)
