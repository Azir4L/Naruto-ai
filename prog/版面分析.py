# -*- coding: utf-8 -*-
"""粗定位：按行/列边缘密度 + 颜色分布，打印当前画面结构，帮助在不看图的情况下判断版面。

用法: py -u prog/版面分析.py <png>
"""
import sys

import numpy as np
from PIL import Image

p = sys.argv[1]
a = np.asarray(Image.open(p).convert("RGB")).astype(int)
H, W = a.shape[:2]
print("size", W, "x", H)
print("mean", a.mean(axis=(0, 1)).round(1))

g = a.mean(axis=2)
# 垂直边缘（水平方向变化）→ 用来找文字/按钮的水平段
ex = np.abs(np.diff(g, axis=1))
ey = np.abs(np.diff(g, axis=0))
row_edge = (ex > 25).sum(axis=1)
print("\n== 行边缘密度（每 40 行聚合，值越大越可能有文字/控件） ==")
for y0 in range(0, H, 40):
    v = int(row_edge[y0:y0 + 40].mean())
    bar = "#" * min(60, v // 3)
    print(f"  y{y0:5d} {v:5d} {bar}")

col_edge = (ey > 25).sum(axis=0)
print("\n== 列边缘密度（每 80 列聚合） ==")
for x0 in range(0, W, 80):
    v = int(col_edge[x0:x0 + 80].mean())
    bar = "#" * min(50, v // 3)
    print(f"  x{x0:5d} {v:5d} {bar}")
