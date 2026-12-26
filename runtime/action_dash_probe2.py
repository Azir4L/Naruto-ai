# -*- coding: utf-8 -*-
"""action_dash_probe2 —— 把「朝向」与「位置」两个变量彻底分开，定论自位移方向。

## 为什么要做这一步
`action_dash_probe.py` 四站结果 Δv **恒为 0.00**（v 从 −3.70 到 −1.18 全一样），
说明位移永远沿世界 u 轴，不是「指向敌人的二维射线」。但同一点附近出现了符号矛盾：
    A 站 u=−0.36 → Δu −4.82（左）
    facing N 段 u=+0.37 → Δu +4.82（右）
两点几乎重合却反号 → 决定因素只能是**朝向**，而 A 站到位时角色朝向是「走过去的方向」。
facing 段的 E/S/W 全 0 是被右墙（x=7.74）吞掉（站位跑到 6.27 后向右冲全程撞墙）。

## 方法（消除贴墙干扰）
每一步不按长按复位，只做：
    1) 回位到 u≈0（若 |u|>1.2 就朝反方向点一下，反复直到收敛）
    2) 用 dir 按 0.22 s 定朝向（此时角色朝向 = dir）
    3) 记录 self0 → act1 10 → 等 1.3 s → self1
四朝向 N(0) / E(2) / S(4) / W(6) 各做 2 轮，看 Δu 是否与朝向一一对应。
判读：Δu 随朝向翻转 → 冲刺方向由朝向决定（可控冲刺）；Δu 恒同号 → 世界固定方向。

用法：py action_dash_probe2.py [--act 10] [--reps 2]
"""
import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR

SQ2 = math.sqrt(2.0)
FACE = [(0, "N", (0.0, +1.0)), (2, "E", (+1.0, 0.0)),
        (4, "S", (0.0, -1.0)), (6, "W", (-1.0, 0.0))]
U_SAFE = 1.2          # |u| 超过它就认为可能贴墙，先回位


def uv(p):
    return p[0], (p[1] + p[2]) / SQ2


def recenter(act, tries=10):
    """把 u 收敛到 |u| < U_SAFE（只动 u 轴，避免改变 v）。"""
    for _ in range(tries):
        u, _v = uv(PM.read()["self"])
        if abs(u) < U_SAFE:
            return PM.read()["self"]
        PR.move(act, 6 if u > 0 else 2, min(1.8, max(0.24, abs(u) / 3.4)))
        time.sleep(0.18)
    return PM.read()["self"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--hold", type=float, default=1.3)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[probe2] pid=%s  act1 %d  reps=%d" % (rd.pid(), a.act, a.reps))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    rows = []
    for rep in range(a.reps):
        print("\n--- rep %d ---" % (rep + 1))
        for ridx, nm, expect in FACE:
            s = recenter(act)
            u0, v0 = uv(s)
            PR.move(act, ridx, 0.24)        # 定朝向（位移 ≈0.4，留在安全区）
            time.sleep(0.30)
            s0 = PM.read()["self"]
            u0, v0 = uv(s0)
            act.send("act1 %d" % a.act)
            time.sleep(a.hold)
            s1 = PM.read()["self"]
            u1, v1 = uv(s1)
            du, dv = u1 - u0, v1 - v0
            mag = math.hypot(du, dv)
            cos = (du * expect[0] + dv * expect[1]) / mag if mag > 1e-6 else 0.0
            ang = math.degrees(math.acos(max(-1.0, min(1.0, cos)))) if mag > 1e-6 else -1
            tag = ("同向" if mag > 1e-6 and ang < 45 else
                   "反向" if mag > 1e-6 and ang > 135 else
                   "侧向" if mag > 1e-6 else "无位移")
            print("  朝向%s(u0=%6.2f) [%6.2f %6.2f] -> [%6.2f %6.2f]  Δu %+6.2f Δv %+6.2f"
                  "  长度 %5.2f  %s" % (nm, u0, u0, v0, u1, v1, du, dv, mag, tag))
            rows.append((nm, u0, du, dv, mag))
            time.sleep(0.20)

    print("\n[probe2] 汇总（按朝向）")
    for nm, _e in [(f[1], None) for f in FACE]:
        sub = [r for r in rows if r[0] == nm]
        if not sub:
            continue
        dus = [r[2] for r in sub]
        print("  %s  Δu: %s  同号=%s" % (nm, ["%+.2f" % d for d in dus],
                                        len(set(1 if d > 0 else -1 for d in dus if abs(d) > 0.2)) <= 1))


if __name__ == "__main__":
    main()
