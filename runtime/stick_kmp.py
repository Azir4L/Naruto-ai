"""stick_kmp.py —— 用键位文件里的权威几何 + 绝对角度驱动摇杆，并验证落点

权威几何（不再靠猜）
--------------------
`D:\\leidian\\LDPlayer14\\vms\\customizeConfigs\\com.tencent.KiHan_2560x1440(火影).kmp`
里的 `ClassKeyboardDisc` 就是游戏摇杆：
    {"class":"ClassKeyboardDisc", "data":{
        "type":1, "origin":{"x":1709,"y":7672}, "radius":772,
        "leftKey":65, "upKey":87, "rightKey":68, "downKey":83}}
坐标是 10000 归一化：
    cx = 1709/10000*2560 = 437.5      cy = 7672/10000*1440 = 1104.8
    rx =  772/10000*2560 = 197.6      ry =  772/10000*1440 = 111.2
和截图实测的盘 bbox（x 251..649、y 930..1309）完全对得上。

`nrtact.c` 里写死的却是 `(400, 1120) r=150`：
    Δ = (-37.5, +15.2) px        ← 中心错，导致每个方向被整体掰一个角度
    r = 150 逻辑（=168 panel x / 84 panel y），与盘不一致

两个缺陷叠加
------------
1. 中心错 → 方向偏差。误差 = atan2(Δcross, r)
2. `do_move()` 用 dx,dy ∈ {-1,0,1} → 斜向向量长 1.414×直向，
   斜向推得远、且贴边时会先从另一个方向出圈

本脚本用**绝对角度**驱动（绕过 do_move 的离散表），并验证帽子的实际落点。

用法
----
    py stick_kmp.py                  # 只打印几何与误差表
    py stick_kmp.py --verify         # 下发 8 个角度并测帽子落点
"""
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrtnet  # noqa: E402

KMP = r"D:\leidian\LDPlayer14\vms\customizeConfigs\com.tencent.KiHan_2560x1440(火影).kmp"

LOGIC_W, LOGIC_H = 2560, 1440
PANEL_W, PANEL_H = 1440, 2560

NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
LEGACY = (400, 1120, 150)

# 帽子检测窗（盘外扩一点，防止帽子被推到边缘时被裁掉）
WIN = dict(x0=210, x1=690, y0=900, y1=1320)


def kmp_disc(path=KMP):
    """从 kmp 里读摇杆圆盘几何，返回 logical 坐标的 (cx, cy, rx, ry)"""
    s = open(path, encoding="utf-8").read()
    j = json.loads(s[s.find("{"):])
    for m in j.get("keyboardMappings", []):
        if m.get("class") == "ClassKeyboardDisc":
            d = m["data"]
            o = d["origin"]
            r = d["radius"]
            cx = o["x"] / 10000.0 * LOGIC_W
            cy = o["y"] / 10000.0 * LOGIC_H
            rx = r / 10000.0 * LOGIC_W
            ry = r / 10000.0 * LOGIC_H
            return dict(cx=cx, cy=cy, rx=rx, ry=ry,
                        keys=(d.get("leftKey"), d.get("upKey"),
                              d.get("rightKey"), d.get("downKey")))
    return None


def to_panel(lx, ly):
    px = int(round(lx * PANEL_W / float(LOGIC_W)))
    py = int(round(ly * PANEL_H / float(LOGIC_H)))
    return max(0, min(PANEL_W - 1, px)), max(0, min(PANEL_H - 1, py))


def point(deg, g, strength=0.95):
    """数学角度（0=正上、顺时针）→ logical 触点，按椭圆盘缩放"""
    a = math.radians(deg)
    return (g["cx"] + g["rx"] * strength * math.sin(a),
            g["cy"] - g["ry"] * strength * math.cos(a))


def knob(im):
    """盘区内最亮的圆形连通块质心（帽子）"""
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    m = g > 183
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


def median_im(n=4, gap=0.08):
    fs = []
    for i in range(n):
        fs.append(shot.full().astype(np.uint8))
        if i < n - 1:
            time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def legacy_err(g):
    """当前 do_move 离散表（配合写死的 400,1120,150）的方向误差"""
    dxs = [0, 1, 1, 1, 0, -1, -1, -1]
    dys = [-1, -1, 0, 1, 1, 1, 0, -1]
    print("\n[why] 现有 do_move 的触点 vs 真实盘心 (%.1f, %.1f)" % (g["cx"], g["cy"]))
    print("      dir  想要     触点(logical)     实际角   误差    推程x   推程y")
    worst = 0.0
    for i, nm in enumerate(NAMES):
        px = LEGACY[0] + dxs[i] * LEGACY[2]
        py = LEGACY[1] + dys[i] * LEGACY[2]
        vx, vy = px - g["cx"], py - g["cy"]
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        worst = max(worst, abs(err))
        print("      %-3s %6.1f°  (%6.1f,%6.1f)   %6.1f°  %+6.1f°  %6.1f %6.1f"
              % (nm, want, px, py, ang, err, vx / g["rx"], vy / g["ry"]))
    print("      → 最大方向偏差 %.1f°" % worst)
    print("      → 斜向 45° 的触点是 (±1,∓1)*150，向量长 %.1f px；"
          "直向只有 %.1f px = **1.414 倍**" % (150 * 1.4142, 150))
    return worst


def verify(g, strength=0.95, n=3):
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.45)
    rest = knob(median_im(6))
    if not rest:
        print("!! 找不到回中帽子")
        return []
    print("\n[verify] 回中帽心 (%.1f, %.1f)   期望盘心 (%.1f, %.1f)   偏差 (%.1f, %.1f)"
          % (rest[0], rest[1], g["cx"], g["cy"],
             rest[0] - g["cx"], rest[1] - g["cy"]))
    real = dict(g, cx=rest[0], cy=rest[1])

    print("      dir  命令角   期望落点          实测落点          落点误差  反算角  误差")
    errs = []
    for i, nm in enumerate(NAMES):
        want = i * 45.0
        tx, ty = point(want, real, strength)
        px0, py0 = to_panel(real["cx"], real["cy"])
        px1, py1 = to_panel(tx, ty)
        act.send("rawdown %d %d" % (px0, py0))
        time.sleep(0.05)
        act.send("rawmove %d %d" % (px1, py1))
        time.sleep(0.22)
        im = median_im(n)
        act.send("rawup")
        time.sleep(0.14)
        k = knob(im)
        if not k:
            print("      %-3s  测不到帽子" % nm)
            continue
        e = math.hypot(k[0] - tx, k[1] - ty)
        vx, vy = k[0] - real["cx"], k[1] - real["cy"]
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        err = (ang - want + 180) % 360 - 180
        errs.append(err)
        print("      %-3s %6.1f°  (%6.1f,%6.1f)  (%6.1f,%6.1f)  %5.1f px  %6.1f° %+6.1f°"
              % (nm, want, tx, ty, k[0], k[1], e, ang, err))
    act.send("reset")
    if errs:
        print("      → 最大方向误差 %.1f°   落点最大偏差见上" % max(abs(e) for e in errs))
    return errs


def main():
    g = kmp_disc()
    if not g:
        print("!! kmp 里没有 ClassKeyboardDisc")
        return 1
    print("[kmp] %s" % KMP)
    print("[kmp] ClassKeyboardDisc  origin=(1709,7672)/10000  radius=772/10000")
    print("[kmp] → logical 盘心 (%.1f, %.1f)  rx=%.1f  ry=%.1f   键位 A/W/D/S=%s"
          % (g["cx"], g["cy"], g["rx"], g["ry"], g["keys"]))

    legacy_err(g)

    p = os.path.join(HERE, "..", "models", "stick_kmp.json")
    json.dump(g, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[kmp] 写入 %s" % p)

    if "--verify" in sys.argv:
        verify(g)
    return 0


if __name__ == "__main__":
    sys.exit(main())
