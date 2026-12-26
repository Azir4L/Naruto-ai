"""stick_center.py —— 决定性实验：验证游戏实际使用的摇杆中心与最大行程

实验设计
--------
把 `setstick` 的半径设成远超盘面（r=400），这样**8 个方向的触点都会落到盘外、
被游戏 clamp 到盘缘**。clamp 只改长度不改方向，所以：
  · 若中心设对，8 个方向的帽子应呈完美 45° 分布，且推程全等于盘半径 R
  · 若中心设错，误差立刻暴露，且能反解出真实中心

一次实验同时给出：真实中心 + 盘半径 R。

用法
----
    py stick_center.py                # 跑实验
    py stick_center.py --dump         # 顺带存 8 张摇杆小图
"""
import math
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrtnet  # noqa: E402

NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
CAP = os.path.join(HERE, "..", ".cap")

# 摇杆所在区域（放大后人工可读）
BOX = (200, 860, 820, 1420)      # x0, y0, x1, y1


def median_im(n=4, gap=0.08):
    fs = []
    for i in range(n):
        fs.append(shot.full().astype(np.uint8))
        if i < n - 1:
            time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def knob_blob(im, hint, rad=300):
    """在 hint 半径内找最亮的圆形连通块（帽子）"""
    x0, y0, x1, y1 = BOX
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    near = ((xx - hint[0]) ** 2 + (yy - hint[1]) ** 2) < rad * rad
    base = (im[y0:y1, x0:x1].astype(np.int16))
    # 帽子 = 盘内最亮、低饱和的圆块
    m = (g > 180) & (np.abs(base.max(axis=2) - base.min(axis=2)) < 70) & near
    if m.sum() < 1200:
        return None
    h, w = m.shape
    lab = np.zeros((h, w), np.int16)
    best = None
    cur = 0
    for sy, sx in np.argwhere(m):
        if lab[sy, sx]:
            continue
        cur += 1
        q = [(sy, sx)]
        lab[sy, sx] = cur
        pts = []
        while q:
            y, x = q.pop()
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if 800 <= len(pts) <= 120000:
            if best is None or len(pts) > len(best):
                best = np.array(pts, dtype=np.float64)
    if best is None:
        return None
    return (float(best[:, 0].mean() + x0), float(best[:, 1].mean() + y0), len(best))


def dump(im, tag):
    x0, y0, x1, y1 = BOX
    crop = Image.fromarray(im[y0:y1, x0:x1]).resize(((x1 - x0) * 2, (y1 - y0) * 2),
                                                    Image.NEAREST)
    d = ImageDraw.Draw(crop)
    for x in range(x0, x1, 50):
        X = (x - x0) * 2
        d.line([(X, 0), (X, crop.height)], fill=(255, 0, 0))
        d.text((X + 2, 2), str(x), fill=(255, 255, 0))
    for y in range(y0, y1, 50):
        Y = (y - y0) * 2
        d.line([(0, Y), (crop.width, Y)], fill=(255, 0, 0))
        d.text((2, Y + 1), str(y), fill=(255, 255, 0))
    os.makedirs(CAP, exist_ok=True)
    crop.save(os.path.join(CAP, "stick_%s.png" % tag))


def sweep(act, cx, cy, r, label, do_dump=False):
    act.send("reset")
    time.sleep(0.5)
    act.send("setstick %d %d %d" % (cx, cy, r))
    time.sleep(0.4)

    rest = knob_blob(median_im(6), hint=(cx, cy), rad=340)
    if rest is None:
        print("!! %s: 找不到回中帽子" % label)
        return None
    hint = (rest[0], rest[1])
    print("\n=== %s   参数 (%d, %d, r=%d) ===" % (label, cx, cy, r))
    print("回中帽心 (%.1f, %.1f)  n=%d" % rest)

    rows = []
    for i, nm in enumerate(NAMES):
        act.send("move %d" % i)
        time.sleep(0.22)
        im = median_im(4)
        act.send("move 8")
        time.sleep(0.14)
        k = knob_blob(im, hint, rad=330)
        if do_dump:
            dump(im, "%s_%d" % (label, i))
        if not k:
            print("  %-3s   测不到" % nm)
            continue
        vx, vy = k[0] - hint[0], k[1] - hint[1]
        mag = math.hypot(vx, vy)
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        err = (ang - i * 45.0 + 180) % 360 - 180
        rows.append((i, nm, vx, vy, mag, ang, err))
        print("  %-3s  Δ(%+7.1f,%+7.1f)  推程 %7.1f  角 %6.1f°  误差 %+6.1f°"
              % (nm, vx, vy, mag, ang, err))
    act.send("reset")
    if rows:
        print("  → 最大|误差| %.1f°   推程 %.1f ~ %.1f" %
              (max(abs(r[6]) for r in rows),
               min(r[4] for r in rows), max(r[4] for r in rows)))
    return dict(rest=rest, rows=rows)


def main():
    act = nrtnet.ActClient()
    do_dump = "--dump" in sys.argv

    # 阶段 1：r 远超盘面 → 全部 clamp 到盘缘，只测方向
    a = sweep(act, 436, 1101, 400, "clamp", do_dump=do_dump)

    if not a or not a["rows"]:
        print("!! 阶段 1 失败，停止")
        return 1

    # 由 clamp 后的球面半径反解盘半径 R
    R = float(np.median([r[4] for r in a["rows"]]))
    print("\n[结论] 盘面半径 R ≈ %.1f px" % R)

    # 若方向仍有系统偏差，用 8 个实测方向反解真实中心
    # 触点 T_i = C + d_i * 400 被 clamp 到 |T-Cg| = R，其中 Cg 是游戏中心
    # 实测帽子位置 K_i 满足 K_i = Cg + R * unit(T_i - Cg)
    # 用最小二乘求 Cg：min Σ |K_i - Cg| = R 且方向一致 → 直接取 8 点圆心
    K = np.array([[a["rest"][0] + r[2], a["rest"][1] + r[3]] for r in a["rows"]])
    Cg = K.mean(axis=0)
    print("[结论] 由帽心圆反解的游戏中心 (%.1f, %.1f)  （回中帽心 %.1f, %.1f）"
          % (Cg[0], Cg[1], a["rest"][0], a["rest"][1]))

    # 阶段 2：用反解中心 + 盘半径，验证误差是否归零
    b = sweep(act, int(round(Cg[0])), int(round(Cg[1])), int(round(R)),
              "fixed", do_dump=do_dump)
    if b and b["rows"]:
        print("\n[结论] 修正后最大|误差| %.1f°" % max(abs(r[6]) for r in b["rows"]))

    import json
    p = os.path.join(HERE, "..", "models", "stick_cal.json")
    json.dump(dict(cx=round(float(Cg[0]), 2), cy=round(float(Cg[1]), 2), r=round(R, 1),
                   before=[dict(dir=r[1], err=r[6], mag=r[4]) for r in a["rows"]],
                   after=[dict(dir=r[1], err=r[6], mag=r[4]) for r in b["rows"]] if b else None,
                   t=time.time()),
              open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[结论] 写入 %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
