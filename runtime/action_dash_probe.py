# -*- coding: utf-8 -*-
"""action_dash_probe —— 判定「技能自位移」的方向到底是什么场（世界轴 / 朝向 / 指向敌人）。

## 为什么这是主线实验
`action_dash_dir.py` 两轮结果：
    x=-6.57 → Δu −1.17（撞左墙，被吞）
    x= 5.40 → Δu −4.82（终点 0.57，距木桩 3.43）
    x=-2.27 → Δu +4.82（终点 2.55，距木桩 1.45）
    x= 2.55 → Δu +4.82（终点 7.38，距木桩 3.38，越过木桩）
两次 `--off 3.0` 同号、两次跨侧反号 → **符号不跟朝向走，跟「我站在木桩哪一侧」走**。
若方向真的是「指向敌人」，那么把自机放到与敌人**不同 v 深度**的位置时，位移应该出现 Δv。
更进一步：在两点各冲一次，两条射线求交即可反解敌人位置 —— 不需要任何内存地址。

## 方法
把自机放在 4 个互相分开的 (u, v) 站位（v 靠 N/S 键，u 靠 E/W 键），每站朝北定一下朝向，
打一次 skill1，记录 (Δu, Δv) 与终点。其中一站额外换 E/S 朝向再打，用来把「朝向」这个变量单独隔离。

用法：py action_dash_probe.py [--act 10] [--hold 1.3]
"""
import argparse
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R

SQ2 = math.sqrt(2.0)
# (u, v) 站位：u 用 dir2(+x)/dir6(−x)，v 用 dir0(+v)/dir4(−v)
STATIONS = [
    ("A u=0 v=-3.4", 0.0, -3.4),
    ("B u=4 v=-3.4", 4.0, -3.4),
    ("C u=-3 v=-1.4", -3.0, -1.4),
    ("D u=7 v=-1.4", 7.0, -1.4),
]


def uv(p):
    return p[0], (p[1] + p[2]) / SQ2


def goto_uv(act, tu, tv, tries=18):
    """把自机收敛到 (tu, tv)。u 与 v 分开收敛，每步按剩余量缩放（最小 0.22 s）。"""
    for _ in range(tries):
        u, v = uv(PM.read()["self"])
        du, dv = tu - u, tv - v
        if abs(du) < 0.7 and abs(dv) < 0.7:
            break
        if abs(du) >= 0.7:
            PR.move(act, 2 if du > 0 else 6, min(1.6, max(0.22, abs(du) / 3.2)))
            time.sleep(0.16)
        if abs(dv) >= 0.7:
            PR.move(act, 0 if dv > 0 else 4, min(1.6, max(0.22, abs(dv) / 3.2)))
            time.sleep(0.16)
    return PM.read()["self"]


def one(act, ridx, hold, label):
    PR.move(act, ridx, 0.22)          # 定朝向（位移 ≈0.35，可接受）
    time.sleep(0.30)
    s0 = PM.read()["self"]
    act.send("act1 10")
    time.sleep(hold)
    s1 = PM.read()["self"]
    u0, v0 = uv(s0)
    u1, v1 = uv(s1)
    du, dv = u1 - u0, v1 - v0
    mag = math.hypot(du, dv)
    ang = math.degrees(math.atan2(dv, du)) if mag > 1e-6 else 0.0
    print("  %-22s 朝向%s  [%6.2f %6.2f] -> [%6.2f %6.2f]  Δu %+6.2f Δv %+6.2f"
          "  长度 %5.2f  角度 %+7.1f°"
          % (label, ridx, u0, v0, u1, v1, du, dv, mag, ang))
    return (u0, v0, u1, v1, du, dv, mag, ang)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--hold", type=float, default=1.3)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[probe] pid=%s  act1 %d" % (rd.pid(), a.act))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    rows = []
    for label, tu, tv in STATIONS:
        R.tap(1024, 88, wait=1.5)     # 复位：把木桩送回它的初始位置
        time.sleep(0.5)
        s = goto_uv(act, tu, tv)
        print("\n[probe] 到位 %s  实际 self=(%6.2f %6.2f %6.2f)  u,v=%6.2f %6.2f"
              % (label, s[0], s[1], s[2], uv(s)[0], uv(s)[1]))
        rows.append((label, 0) + one(act, 0, a.hold, label + " /N"))

    # 在同一站位把朝向换掉，隔离「朝向」这个变量
    print("\n[probe] 朝向隔离：同一站位依次 N / E / S / W")
    R.tap(1024, 88, wait=1.5)
    time.sleep(0.5)
    goto_uv(act, 0.0, -2.2)
    for ridx, nm in ((0, "N"), (2, "E"), (4, "S"), (6, "W")):
        s = PM.read()["self"]
        if abs(uv(s)[0]) > 6.5:
            goto_uv(act, 0.0, -2.2)
        one(act, ridx, a.hold, "facing " + nm)

    print("\n[probe] 判读：各站 Δv 恒 0 → 世界 u 轴固定方向；Δv 随站位变化 → 指向敌人（可三角定位）")


if __name__ == "__main__":
    main()
