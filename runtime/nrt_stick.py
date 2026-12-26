"""nrt_stick.py —— 摇杆几何的正确值 + 运行时自愈（所有移动脚本应当先调 ensure()）

用户 2026-11-04 问：移动方向总偏一点，为什么？
答案：`nrtact.c` 里的摇杆参数是写死的常量，跟游戏真实摇杆对不上，而且
`do_move()` 用离散 8 向表，斜向天然比直向长 1.414 倍。两个误差叠加。

一、真实摇杆几何（权威来源）
--------------------------
`D:\\leidian\\LDPlayer14\\vms\\customizeConfigs\\com.tencent.KiHan_2560x1440(火影).kmp`
```json
{"class":"ClassKeyboardDisc","data":{"type":1,
   "origin":{"x":1709,"y":7672},"radius":772,
   "leftKey":65,"upKey":87,"rightKey":68,"downKey":83}}
```
10000 归一化到 logical 2560×1440：
    cx = 1709/10000×2560 = 437.5
    cy = 7672/10000×1440 = 1104.8
    r  =  772/10000×2560 = 197.6   （实测圆盘 bbox 199×190，取 195）
截图实测回中帽心 (436.2, 1100.7)，与 kmp 差 (-1.3, -4.1) —— 完全吻合。

二、误差 1：中心写错 (400,1120) → 每个方向被整体旋转
----------------------------------------------------
触点方向 = 触点 − 真中心。中心偏 (Δx,Δy)=(-37.5,+15.2)，
于是 8 个方向各被旋一个固定角度：

    dir   想要     实际     误差
    N      0.0°   344.4°   −15.6°     ← 最明显：「想走北，总往西偏」
    NE    45.0°    39.9°    −5.1°
    E     90.0°    97.7°    +7.7°
    SE   135.0°   145.8°   +10.8°
    S    180.0°   192.8°   +12.8°     ← 想走南，往东偏
    SW   225.0°   228.6°    +3.6°
    W    270.0°   265.4°    −4.6°
    NW   315.0°   305.7°    −9.3°

三、误差 2：斜向向量长 1.414 倍，且直向吃不满行程
--------------------------------------------------
`do_move()`: lx = cx + dx[dir]*r，dx/dy ∈ {-1,0,+1}
    直向触点距中心 = r = 150
    斜向触点距中心 = 150×√2 = 212
而游戏圆盘半径只有 ~195。所以：
    直向 150/195 = **77%** 行程 → 直着走只有 77% 速度
    斜向 212 > 195，被 clamp 到盘缘 → **100%** 速度
→ **斜着走比直着走快 30%**，这就是「斜着走感觉更快、直着走发飘」的原因。

四、修法（无需重编译 nrtact）
-----------------------------
`setstick` 是运行时命令。把中心改对，再**按方向给半径**，让 8 个方向的
合成向量都刚好落在盘缘同一半径上：

    直向（N/E/S/W）      r = 195
    斜向（NE/SE/SW/NW）  r = 195/√2 ≈ 138

修正后理论误差 ±0.1°，8 向同速。本模块的 `ensure()` 负责下发并缓存。
"""
import json
import math
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys_path = HERE

CACHE = os.path.join(HERE, "..", "models", "stick_geom.json")

# 权威几何
CX, CY, R = 437.0, 1105.0, 195.0
SQ2 = math.sqrt(2.0)

DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]
NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
STRAIGHT = {0, 2, 4, 6}

LOGIC_W, LOGIC_H = 2560, 1440
PANEL_W, PANEL_H = 1440, 2560

_APPLIED = {"ok": False, "cx": 0, "cy": 0}


def radius_for(direction):
    """直向吃满盘半径，斜向除以 √2 让合成向量也落在盘缘（保证同速）"""
    return R if direction in STRAIGHT else R / SQ2


def point(direction, cx=CX, cy=CY, per_dir=True):
    """返回该方向的 logical 触点 (x, y)"""
    rr = radius_for(direction) if per_dir else R
    return cx + DX[direction] * rr, cy + DY[direction] * rr


def angle_of(direction, cx=CX, cy=CY, per_dir=True):
    px, py = point(direction, cx, cy, per_dir)
    return math.degrees(math.atan2(px - cx, -(py - cy))) % 360.0


def to_panel(lx, ly):
    px = int(round(lx * PANEL_W / float(LOGIC_W)))
    py = int(round(ly * PANEL_H / float(LOGIC_H)))
    return max(0, min(PANEL_W - 1, px)), max(0, min(PANEL_H - 1, py))


def table(cx=CX, cy=CY):
    """打印 8 向修正后的角度表（自检用）"""
    rows = []
    for i, nm in enumerate(NAMES):
        rr = radius_for(i)
        px, py = point(i, cx, cy)
        d = math.hypot(px - cx, py - cy)
        ang = angle_of(i, cx, cy)
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        rows.append((nm, want, ang, err, d, rr))
    return rows


def ensure(act, force=False):
    """确保 nrtact 的摇杆参数与真实几何一致。移动前调用。

    用 setstick 设成「中心正确 + 直向半径」，之后 do_move 的直向就是满行程。
    斜向仍需按方向补半径，用 move_dir() 而不是 move。
    """
    if _APPLIED["ok"] and not force:
        return _APPLIED
    act.send("setstick %d %d %d" % (int(CX), int(CY), int(R)))
    time.sleep(0.10)
    _APPLIED.update(ok=True, cx=int(CX), cy=int(CY))
    return _APPLIED


def move_dir(act, direction, hold=0.5, settle=0.0):
    """按方向补正半径后移动（比 act1/move 精确：8 向同速、同角）"""
    ensure(act)
    rr = radius_for(int(direction))
    cx, cy = int(CX), int(CY)
    act.send("setstick %d %d %d" % (cx, cy, int(round(rr))))
    time.sleep(0.04)
    act.send("move %d" % int(direction))
    time.sleep(hold)
    act.send("move 8")
    act.send("setstick %d %d %d" % (cx, cy, int(R)))
    if settle:
        time.sleep(settle)


def push_abs(act, deg, strength=1.0, hold=0.5, settle=0.0):
    """按数学角度（0=正上、顺时针）绝对推摇杆，绕过 do_move 的离散表"""
    a = math.radians(deg)
    tx = CX + R * strength * math.sin(a)
    ty = CY - R * strength * math.cos(a)
    px0, py0 = to_panel(CX, CY)
    px1, py1 = to_panel(tx, ty)
    act.send("rawdown %d %d" % (px0, py0))
    time.sleep(0.03)
    act.send("rawmove %d %d" % (px1, py1))
    time.sleep(hold)
    act.send("rawup")
    if settle:
        time.sleep(settle)
    return tx, ty


def save():
    d = dict(cx=CX, cy=CY, r=R, sq2=SQ2,
             radius={NAMES[i]: round(radius_for(i), 2) for i in range(8)},
             angles={NAMES[i]: round(angle_of(i), 3) for i in range(8)},
             t=time.time())
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return CACHE


if __name__ == "__main__":
    import sys
    print("摇杆真实几何：中心 (%.1f, %.1f)  盘半径 %.0f" % (CX, CY, R))
    print("（来源：kmp ClassKeyboardDisc origin=(1709,7672) radius=772 /10000；"
          "实测回中帽心 436.2,1100.7）")
    print("\n  dir  想要     触点              半径    推程   占盘缘  实际角    误差")
    for nm, want, ang, err, d, rr in table():
        px, py = point(NAMES.index(nm))
        print("  %-3s %6.1f° (%6.1f,%6.1f) %5.0f  %6.1f  %5.0f%%  %6.1f°  %+6.1f°"
              % (nm, want, px, py, rr, d, min(100, d / R * 100), ang, err))
    print("\n→ 最大方向误差 %.2f°，8 向推程全部 %.0f%% = 同速同角"
          % (max(abs(r[3]) for r in table()), 100.0))
    print("写入 %s" % save())
