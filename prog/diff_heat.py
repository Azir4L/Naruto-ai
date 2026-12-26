# -*- coding: utf-8 -*-
"""两帧差分热区：按 32x32 块算 MAD，打印差异最大的若干块（含 bbox/中心），
并把热区叠加图存成 <out>.png 便于人工核对。

用法: py -u diff_heat.py <a.png> <b.png> [out.png]
"""
import sys

import numpy as np
from PIL import Image


def main():
    a = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(int)
    b = np.asarray(Image.open(sys.argv[2]).convert("RGB")).astype(int)
    H = min(a.shape[0], b.shape[0])
    W = min(a.shape[1], b.shape[1])
    a, b = a[:H, :W], b[:H, :W]
    d = np.abs(a - b).mean(axis=2)
    B = 32
    gh, gw = H // B, W // B
    blocks = []
    for gy in range(gh):
        for gx in range(gw):
            v = float(d[gy * B:(gy + 1) * B, gx * B:(gx + 1) * B].mean())
            blocks.append((v, gx * B, gy * B))
    blocks.sort(reverse=True)
    print(f"diff mean={d.mean():.2f} max={d.max():.0f}")
    print("== top 25 diff blocks (32x32) ==")
    for v, x, y in blocks[:25]:
        print(f"  mad={v:6.2f} bbox=({x},{y})-({x + B},{y + B}) center=({x + B // 2},{y + B // 2})")
    # 粗粒度直方：每 1/8 屏的最大块差
    print("\n== 8x8 网格最大块差 ==")
    for gy in range(8):
        row = []
        for gx in range(8):
            sub = d[gy * H // 8:(gy + 1) * H // 8, gx * W // 8:(gx + 1) * W // 8]
            row.append("%4.0f" % sub.mean())
        print("  " + " ".join(row))
    if len(sys.argv) > 3:
        heat = (np.clip(d / max(1.0, d.max()), 0, 1) * 255).astype(np.uint8)
        Image.fromarray(heat).save(sys.argv[3])
        print("heat ->", sys.argv[3])


if __name__ == "__main__":
    main()
