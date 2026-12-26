# -*- coding: utf-8 -*-
"""分区域对比当前帧与若干参考帧，逐区域给出最像的参考。

用途：在看不到图的情况下判断"现在处在哪个界面"。把屏幕切成固定语义区域
（顶栏、左上、中央、右下技能轮、左下摇杆等），对每个区域算 MAD，取最小者，
再看哪张参考帧在多数区域胜出。

用法:
  py -u region_cmp.py <cur.png> <ref1.png> <ref2.png> ...
区域定义按 2560x1440 基准，自动按实际宽高缩放。
"""
import sys

import numpy as np
from PIL import Image

# (name, x0, y0, x1, y1) 归一化到 0..1
REGIONS = [
    ("顶栏", 0.30, 0.00, 0.70, 0.09),
    ("左上角", 0.00, 0.00, 0.22, 0.18),
    ("右上角", 0.78, 0.00, 1.00, 0.18),
    ("中央", 0.35, 0.35, 0.65, 0.65),
    ("右下技能轮", 0.62, 0.50, 1.00, 0.95),
    ("左下摇杆", 0.05, 0.60, 0.35, 0.95),
    ("底部中央", 0.35, 0.85, 0.65, 1.00),
]


def load(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(float)


def region_mad(a, b, r):
    H, W = a.shape[:2]
    x0, y0, x1, y1 = int(r[1] * W), int(r[2] * H), int(r[3] * W), int(r[4] * H)
    pa = a[y0:y1, x0:x1]
    pb = b[y0:y1, x0:x1]
    h = min(pa.shape[0], pb.shape[0])
    w = min(pa.shape[1], pb.shape[1])
    pa, pb = pa[:h, :w], pb[:h, :w]
    return float(np.abs(pa - pb).mean()), float(pa.mean()), float(pb.mean())


def main():
    cur = load(sys.argv[1])
    refs = [(p, load(p)) for p in sys.argv[2:]]
    print(f"cur={sys.argv[1]} size={cur.shape[1]}x{cur.shape[0]}")
    votes = {}
    for r in REGIONS:
        cells = []
        for p, a in refs:
            mad, mc, mr = region_mad(cur, a, r)
            cells.append((mad, p, mc, mr))
        cells.sort()
        best = cells[0]
        print(f"\n[{r[0]}]")
        for mad, p, mc, mr in cells:
            flag = "  <== best" if p == best[1] else ""
            print(f"   mad={mad:6.2f} cur_lum={mc:6.1f} ref_lum={mr:6.1f}  {p}{flag}")
        votes[best[1]] = votes.get(best[1], 0) + 1
    print("\n== 区域胜出统计（越集中说明越像同一界面） ==")
    for p, n in sorted(votes.items(), key=lambda kv: -kv[1]):
        print(f"  {n:2d}/{len(REGIONS)}  {p}")


if __name__ == "__main__":
    main()
