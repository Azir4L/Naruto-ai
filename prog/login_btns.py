# -*- coding: utf-8 -*-
"""量登录页四个「与xx好友玩」按钮 + 协议复选框的真实坐标（2560x1440）。

为什么重写：新版本 1.80.80.8 的登录页按钮排比旧坐标表低了约 265 px，
relaunch.py 里 (2120,1075) 这类老坐标会打空。这个脚本不猜行带，
直接按「高饱和绿/蓝按钮色」在整帧下半部做连通块（cv2，快）。

用法: py -u login_btns.py <png>
"""
import sys

import cv2
import numpy as np
from PIL import Image


def show(tag, mask, min_area, want=None):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    rows = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area:
            continue
        if want and not want(w, h):
            continue
        rows.append((area, x, y, w, h))
    rows.sort(reverse=True)
    print(f"[{tag}] comps={len(rows)}")
    for area, x, y, w, h in rows[:8]:
        print(f"  area={area:6d} bbox=({x},{y})-({x + w - 1},{y + h - 1}) "
              f"w={w} h={h} center=({x + w // 2},{y + h // 2})")
    return rows


def main():
    p = sys.argv[1]
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W = a.shape[:2]
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    sat = mx - mn
    lum = a.mean(axis=2)
    print(f"{p} size={W}x{H}")

    # 只在下五分之一找按钮排
    y0 = int(0.80 * H)
    z = np.zeros((H, W), bool)
    z[y0:] = True

    green = ((g - r > 25) & (g - b > 15) & (sat > 40) & z).astype(np.uint8) * 255
    blue = ((b - r > 45) & (b - g > 25) & (sat > 60) & z).astype(np.uint8) * 255
    btn = lambda w, h: 60 <= w <= 700 and 20 <= h <= 160          # noqa: E731

    gs = show("GREEN", green, 3000, btn)
    bs = show("BLUE", blue, 3000, btn)

    # 协议复选框：左侧浅灰小方块
    yb0, yb1 = int(0.86 * H), int(0.99 * H)
    cb = np.zeros((H, W), bool)
    cb[yb0:yb1] = (sat[yb0:yb1] < 30) & (lum[yb0:yb1] > 90) & (lum[yb0:yb1] < 180)
    cb[:, int(0.14 * W):] = False
    cbs = show("CHECKBOX", cb.astype(np.uint8) * 255, 300,
               lambda w, h: 18 <= w <= 60 and 18 <= h <= 60 and abs(w - h) <= 14)

    # 汇总：推断「与安卓好友玩」= 绿色按钮里最靠右的那个
    cand = [x for x in gs] + [x for x in bs]
    if cand:
        best = sorted(cand, key=lambda t: -(t[3] * t[4]))[:4]
        best.sort(key=lambda t: t[1])
        print("\n== 建议点击点（按 x 排序，前 4 个最大的按钮块）==")
        for area, x, y, w, h in best:
            print(f"  center=({x + w // 2},{y + h // 2}) bbox=({x},{y})-({x + w - 1},{y + h - 1}) area={area}")
    if cbs:
        area, x, y, w, h = cbs[0]
        print(f"  协议框 center=({x + w // 2},{y + h // 2})")


if __name__ == "__main__":
    main()
