#!/usr/bin/env python
"""
measure_cross.py — 量出 Android「指针位置」覆盖层十字线的交点（显示坐标）

PointerLocationView 会画满屏的竖直/水平线，交点就是当前触摸的显示位置。
相对「没触摸时的基线帧」做差，竖线所在列/横线所在行的差异像素数会暴涨，
据此定位精确到 1px 的显示坐标。

  py measure_cross.py base.png held.png
  py measure_cross.py base.png held.png --json
"""
import json
import sys

import numpy as np
from PIL import Image


def load(path):
    return np.array(Image.open(path).convert("RGB"), dtype=np.int16)


def main():
    base_p, held_p = sys.argv[1], sys.argv[2]
    a = load(base_p)
    b = load(held_p)
    h, w = a.shape[:2]

    diff = (np.abs(b - a).sum(axis=2) > 24)
    col_hits = diff.sum(axis=0)
    row_hits = diff.sum(axis=1)

    # 竖线：整列大量差异；横线：整行大量差异
    cx = int(np.argmax(col_hits))
    cy = int(np.argmax(row_hits))
    out = {
        "size": [w, h],
        "cross": [cx, cy],
        "col_peak": int(col_hits[cx]),
        "row_peak": int(row_hits[cy]),
        "col_ratio": round(float(col_hits[cx]) / h, 3),
        "row_ratio": round(float(row_hits[cy]) / w, 3),
    }
    if "--json" in sys.argv:
        print(json.dumps(out))
    else:
        print(f"size={w}x{h}  cross=({cx},{cy})  "
              f"col {out['col_peak']}/{h}  row {out['row_peak']}/{w}")


if __name__ == "__main__":
    main()
