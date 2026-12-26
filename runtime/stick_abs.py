"""stick_abs.py —— 用绝对坐标驱动摇杆（不走 setstick / do_move 的离散 8 向）

为什么换绝对坐标
----------------
`nrtact.c` 的 `do_move()` 是：
    lx = cx + dx[dir] * r
    ly = cy + dy[dir] * r
`dx/dy` 只有 -1/0/+1，所以**斜向 (1,1) 的向量长度是正/横的 1.414 倍**，
斜向推得比直向远；再加上中心一旦与游戏真实盘心不符，方向就被掰弯。
两个误差叠加，就是「想走 W 却总偏一点」的根因。

绝对坐标做法：
  触点 = 盘心 + R * (sin θ, -cos θ)，θ 是数学角度（0=正上方）
斜向也是同一个 R，方向严格 45° 等分，不再有 1.414 倍问题。

坐标两套
--------
  logical (游戏 landscape) 2560x1440 —— 截图坐标就是这一套
  panel   (物理触摸屏)     1440x2560 —— rawdown/rawmove 吃这一套
      px = lx * 1440 / 2560,  py = ly * 2560 / 1440

用法
----
    py stick_abs.py --dir W --hold 1.5 --shot
    py stick_abs.py --deg 270 --hold 1.0
    py stick_abs.py --cal            # 只是回中 + 打点，标定用
"""
import argparse
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtnet  # noqa: E402

LOGIC_W, LOGIC_H = 2560, 1440
PANEL_W, PANEL_H = 1440, 2560

# 盘心：多次「回中帽子质心」实测稳定在 (436, 1100)（logical）
CENTER = (436.0, 1100.0)
RADIUS = 118.0                      # logical 推程；实测盘半径 ~150，留余量不吃 clamp

DIRS = {"N": 0.0, "NE": 45.0, "E": 90.0, "SE": 135.0,
        "S": 180.0, "SW": 225.0, "W": 270.0, "NW": 315.0}
OPP = {"N": "S", "NE": "SW", "E": "W", "SE": "NW",
       "S": "N", "SW": "NE", "W": "E", "NW": "SE"}

CAP = os.path.join(HERE, "..", ".cap")


def to_panel(lx, ly):
    """logical(2560x1440) -> panel(1440x2560)"""
    px = int(round(lx * PANEL_W / float(LOGIC_W)))
    py = int(round(ly * PANEL_H / float(LOGIC_H)))
    px = max(0, min(PANEL_W - 1, px))
    py = max(0, min(PANEL_H - 1, py))
    return px, py


def target(deg, radius=None, center=None):
    """数学角度 -> logical 触点坐标（0°=正上，90°=右，顺时针）"""
    r = RADIUS if radius is None else radius
    cx, cy = CENTER if center is None else center
    a = math.radians(deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


def press(act, deg, hold=0.6, radius=None, center=None, settle=0.0, release=True):
    """按下摇杆中心 → 移到 deg 方向 → 保持 hold 秒 → 松开"""
    cx, cy = CENTER if center is None else center
    tx, ty = target(deg, radius, center)
    px0, py0 = to_panel(cx, cy)
    px1, py1 = to_panel(tx, ty)
    act.send("rawdown %d %d" % (px0, py0))
    time.sleep(0.03)                       # 先落在中心，游戏才认这是摇杆
    act.send("rawmove %d %d" % (px1, py1))
    time.sleep(hold)
    if release:
        act.send("rawup")
        if settle:
            time.sleep(settle)
    return (tx, ty)


def tap_panel(act, lx, ly, ms=60):
    px, py = to_panel(lx, ly)
    act.send("rawtap %d %d %d" % (px, py, ms))


def sweep(act, order=None, hold=0.55, shotdir=None):
    """顺序走一遍，可选每步截图"""
    order = order or list(DIRS)
    for nm in order:
        press(act, DIRS[nm], hold=hold, settle=0.22)
        print("  %-3s deg=%5.1f  hold=%.2fs" % (nm, DIRS[nm], hold))
        if shotdir:
            _shot(nm)


def _shot(tag):
    try:
        from PIL import Image
        import shot as SH
        im = SH.full()
        os.makedirs(CAP, exist_ok=True)
        p = os.path.join(CAP, "abs_%s.png" % tag)
        Image.fromarray(im).resize((1280, 720)).save(p)
        print("     shot -> %s" % p)
    except Exception as e:                     # noqa: BLE001
        print("     shot failed: %r" % (e,))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", help="N/NE/E/SE/S/SW/W/NW")
    ap.add_argument("--deg", type=float, help="数学角度（0=上，顺时针）")
    ap.add_argument("--hold", type=float, default=1.0)
    ap.add_argument("--radius", type=float, default=RADIUS)
    ap.add_argument("--shot", action="store_true")
    ap.add_argument("--sweep", action="store_true", help="8 向各走一遍")
    ap.add_argument("--back", action="store_true", help="走完再反向走回")
    a = ap.parse_args()

    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.35)

    if a.sweep:
        sweep(act, hold=a.hold, shotdir=CAP if a.shot else None)
        return 0

    deg = a.deg
    nm = a.dir
    if nm:
        nm = nm.upper()
        if nm not in DIRS:
            print("未知方向 %s" % nm)
            return 2
        deg = DIRS[nm]
    if deg is None:
        print("给 --dir 或 --deg")
        return 2

    if a.shot:
        _shot("before_%s" % (nm or int(deg)))
    t = press(act, deg, hold=a.hold, radius=a.radius, settle=0.25)
    print("  -> %.1f°  触点 logical (%.1f, %.1f)  panel %s" % (deg, t[0], t[1], to_panel(*t)))
    if a.shot:
        _shot("after_%s" % (nm or int(deg)))
    if a.back and nm:
        press(act, DIRS[OPP[nm]], hold=a.hold, settle=0.25)
        print("  -> 反向 %s 回位" % OPP[nm])
        if a.shot:
            _shot("back_%s" % nm)
    act.send("reset")
    return 0


if __name__ == "__main__":
    sys.exit(main())
