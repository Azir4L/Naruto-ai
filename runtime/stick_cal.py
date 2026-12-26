"""stick_cal.py —— 摇杆几何标定 + 方向误差闭环验证

根因（可计算，不是玄学）
------------------------
`nrtact.c` 的摇杆参数是硬编码常量：
    int nrt_stick_cx = 400, nrt_stick_cy = 1120, nrt_stick_r = 150;
`do_move()` 把触点放在 `(cx + dx*dir*r, cy + dy*dir*r)`，
但游戏按**真实圆盘中心**解释方向。中心一旦错 (dx0, dy0)，
每个方向都被加了一个固定角度误差：

    N  → 偏 atan2(dx0, r - dy0)
    E  → 偏 atan2(dy0, r + dx0)
    …

这就是「想走 W/E/N/S 却总偏一点点」的来源。半径错只影响速度
（触点出圈会被 clamp 到圈上，方向不变），中心错才掰弯方向。

本脚本两步
----------
1. **测真实中心**：摇杆回中时，帽子就画在圆盘中心 → 找帽子质心即中心。
2. **闭环验证**：逐个下发 8 向，再截图看帽子被画到哪儿，
   用「帽子质心 − 真实中心」算出真实方向角，与期望角对比。

用法
----
    py stick_cal.py                 # 测量 + 打印误差表
    py stick_cal.py --apply         # 测量后下发 setstick，并复测
    py stick_cal.py --verify        # 只做 8 向闭环验证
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

CACHE = os.path.join(HERE, "..", "models", "stick_cal.json")

WIN = dict(x0=200, x1=800, y0=830, y1=1420)
DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]
NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def _blob(mask, min_px, max_px):
    """最大连通域，返回 (N,2) x,y 数组或 None"""
    h, w = mask.shape
    lab = np.zeros((h, w), np.int16)
    best = None
    cur = 0
    for y0, x0 in np.argwhere(mask):
        if lab[y0, x0]:
            continue
        cur += 1
        q = [(y0, x0)]
        lab[y0, x0] = cur
        pts = []
        while q:
            y, x = q.pop()
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if min_px <= len(pts) <= max_px:
            if best is None or len(pts) > len(best):
                best = np.array(pts, dtype=np.float64)
    return best


def knob_center(im, near=None, rad=260):
    """找摇杆帽子质心（全分辨率坐标）。near=None 时在 WIN 内全局找。"""
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    R, G, B = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    # 帽子是圆盘内最亮的青白色块；圆盘背景是暗灰蓝
    m = (g > 185) & ((B - R) > 25)
    if near is not None:
        yy, xx = np.mgrid[y0:y1, x0:x1]
        m &= ((xx - near[0]) ** 2 + (yy - near[1]) ** 2) < rad * rad
    b = _blob(m, min_px=1500, max_px=60000)
    if b is None:
        return None
    return float(b[:, 0].mean() + x0), float(b[:, 1].mean() + y0), len(b)


def ring_center(tries=3):
    """回中时的帽子质心 = 圆盘真实中心"""
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.35)
    pts = []
    for _ in range(tries):
        c = knob_center(shot.full())
        if c:
            pts.append(c[:2])
        time.sleep(0.1)
    if not pts:
        return None
    a = np.array(pts)
    return float(a[:, 0].mean()), float(a[:, 1].mean()), len(pts)


def travel_radius(center, tries=2):
    """推满某个方向后帽子离中心多远 = 满行程半径（会被 clamp，等价圆盘半径）"""
    act = nrtnet.ActClient()
    best = 0.0
    for d in (0, 2, 4, 6):
        act.send("move %d" % d)
        time.sleep(0.16)
        c = knob_center(shot.full(), near=center, rad=320)
        if c:
            best = max(best, math.hypot(c[0] - center[0], c[1] - center[1]))
        act.send("move 8")
        time.sleep(0.12)
    act.send("reset")
    return best


def angle_table(center, code, label):
    print("\n%s  触点基 (cx=%d, cy=%d, r=%d)  真中心 (%.1f, %.1f)"
          % (label, code[0], code[1], code[2], center[0], center[1]))
    print("  dir  想要     实际     误差     推程")
    rows = []
    for i, nm in enumerate(NAMES):
        px = code[0] + DX[i] * code[2]
        py = code[1] + DY[i] * code[2]
        vx, vy = px - center[0], py - center[1]
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        mag = math.hypot(vx, vy)
        rows.append((nm, want, ang, err, mag))
        print("  %-3s %6.1f° %7.1f°  %+6.1f°  %6.1f px" % (nm, want, ang, err, mag))
    worst = max(abs(r[3]) for r in rows)
    print("  → 最大方向误差 %.1f°" % worst)
    return rows, worst


def verify(center, code=None):
    """闭环：逐个下发，看帽子被画到哪里，反算真实方向"""
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.3)
    print("\n[verify] 闭环方向验证（用帽子渲染位置反算真实方向）")
    print("  dir  想要     实测     误差     推程")
    rows = []
    for i, nm in enumerate(NAMES):
        act.send("move %d" % i)
        time.sleep(0.16)
        c = knob_center(shot.full(), near=center, rad=340)
        act.send("move 8")
        time.sleep(0.10)
        if not c:
            print("  %-3s  测不到帽子" % nm)
            continue
        vx, vy = c[0] - center[0], c[1] - center[1]
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        mag = math.hypot(vx, vy)
        rows.append((nm, want, ang, err, mag))
        print("  %-3s %6.1f° %7.1f°  %+6.1f°  %6.1f px" % (nm, want, ang, err, mag))
    act.send("reset")
    if rows:
        print("  → 最大方向误差 %.1f°" % max(abs(r[3]) for r in rows))
    return rows


def main():
    apply_ = "--apply" in sys.argv

    print("[cal] 步骤 1：测真实圆盘中心（回中帽子质心）")
    c = ring_center()
    if not c:
        print("!! 没测到摇杆帽子。游戏不在训练场 / 摇杆被 UI 遮挡？")
        return 1
    cx, cy, n = c
    print("     真实中心 (%.1f, %.1f)  来自 %d 帧" % (cx, cy, n))

    r = travel_radius((cx, cy))
    print("     满行程半径 ≈ %.1f px" % r)
    rad = int(round(r)) if r > 40 else 150

    code = (400, 1120, 150)
    rows, worst = angle_table((cx, cy), code, "[cal] 现有硬编码的误差")

    d = dict(cx=int(round(cx)), cy=int(round(cy)), r=rad,
             measured=dict(cx=cx, cy=cy, r=r),
             legacy=dict(cx=400, cy=1120, r=150, worst_err=worst),
             t=time.time())
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[cal] setstick 指令：setstick %d %d %d" % (d["cx"], d["cy"], d["r"]))
    print("      缓存写入 %s" % CACHE)

    if apply_:
        act = nrtnet.ActClient()
        act.send("setstick %d %d %d" % (d["cx"], d["cy"], d["r"]))
        time.sleep(0.3)
        print("\n[cal] 已下发 setstick，开始闭环验证")
        verify((cx, cy))
    else:
        print("\n[cal] 未下发（加 --apply 生效）")

    if "--verify" in sys.argv:
        verify((cx, cy))
    return 0


if __name__ == "__main__":
    sys.exit(main())
