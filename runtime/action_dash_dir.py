# -*- coding: utf-8 -*-
"""action_dash_dir —— 验证「技能自位移是朝敌人冲刺」而不是朝向/固定方向。

## 观察到的事实
`action_shift_facing.py`（N/E/S/W 四朝向）：
    skill1  N +4.82 / E +4.82 / S -4.82 / W -4.82
    skill3  N +3.24 / E +3.24 / S -3.24 / W -3.24
规律不是「跟朝向走」（否则 N/S 应该是 Δv 而不是 Δu），而是**符号由我方站在敌人的哪一侧决定**。
训练场复位后木桩固定在出生点 x=4.0，所以合理的解释是：这些招式带**朝敌人冲刺**。

## 本脚本的判据
把自机分别放到敌人的**左侧**（x≈-6）和**右侧**（x≈+6），各打一次 skill1：
    若「朝敌人冲刺」→ 左侧位移 +u、右侧位移 -u，且**终点都停在敌人附近**
    若「固定方向」  → 两侧同号
    若「跟朝向」    → 需要先把朝向设成同一方向再测（本脚本会顺带做一次）

用法：py action_dash_dir.py [--act 10] [--off 6.0]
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
SPAWN_X = 4.0        # 训练场木桩出生点 x（复位后恒定）


def duv(p, q):
    return (p[0] - q[0], (p[1] + p[2]) / SQ2 - (q[1] + q[2]) / SQ2)


def goto_x(act, target):
    """把 |x − target| 收敛到 <0.8（只走 u 轴）。"""
    for _ in range(14):
        x = PM.read()["self"][0]
        if abs(x - target) < 0.8:
            return PM.read()["self"]
        d = 2 if x < target else 6
        step = min(1.6, max(0.22, abs(target - x) / 3.2))
        PR.move(act, d, step)
        time.sleep(0.18)
    return PM.read()["self"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--off", type=float, default=6.0)
    ap.add_argument("--hold", type=float, default=1.25)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[dash] pid=%s  act1 %d" % (rd.pid(), a.act))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    for side, tx in (("左侧 x=%.1f" % -a.off, -a.off), ("右侧 x=%.1f" % a.off, a.off)):
        R.tap(1024, 88, wait=1.6)          # 复位：木桩回出生点
        time.sleep(0.6)
        s0 = goto_x(act, tx)
        time.sleep(0.3)
        s0 = PM.read()["self"]
        # 记录"设定朝向"：先朝 N 按一下，确保两次测试朝向一致
        PR.move(act, 0, 0.20)
        time.sleep(0.25)
        s0 = PM.read()["self"]
        act.send("act1 %d" % a.act)
        time.sleep(a.hold)
        s1 = PM.read()["self"]
        du, dv = duv(s1, s0)
        print("  %s  self0=[%6.2f %6.2f %6.2f]  self1=[%6.2f %6.2f %6.2f]  "
              "Δu %+6.2f Δv %+6.2f  终点距.x=%.1f木桩 %.2f"
              % (side, s0[0], s0[1], s0[2], s1[0], s1[1], s1[2], du, dv,
                 SPAWN_X, abs(s1[0] - SPAWN_X)))
        time.sleep(0.2)

    print("\n[dash] 判读：两侧 Δu 反号 → 朝敌人/朝目标冲刺；同号 → 固定方向或跟朝向")


if __name__ == "__main__":
    main()
