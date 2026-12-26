# -*- coding: utf-8 -*-
"""action_shift_facing —— 验证「技能自位移随朝向走」（不是击退、也不是固定方向）。

## 为什么
2026-11-05 `action_recoil.py` 测出 skill1 / extra 各 4.82、c3a 3.65、c3c2 3.48、
skill3 3.24 的**自身地面位移**。两次独立测量里 skill1 的 Δx 符号相反（+4.82 / −4.82），
说明它不是一个固定方向的位移 —— 最可能是**前冲**：朝哪走就朝哪冲。

这直接改写两条已有结论：
  1. 「普攻 0 伤害、技能才命中」的距离逻辑要加一项：招式自己会改变距离。
  2. 采集器「贴身就放技能」的假设不成立 —— 一次 skill1 就把自己送到 4.8 身位外。

## 方法
对每个动作、每个朝向（N=0 / E=2 / S=4 / W=6）各测一次：
  复位 → 短按朝向 0.25 s 定朝向（位移可忽略）→ 记录 self0 → 发动作 → 等 1.1 s → self1
  输出 (Δx, Δv) 与朝向的夹角 → 夹角小说明「顺着朝向冲」，接近 180° 说明「反向冲」。

用法：py action_shift_facing.py [--acts 10,12,14] [--reps 1]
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
NAME = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
        14: "extra", 15: "summon", 16: "scroll",
        17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
# 朝向 -> (方向键 idx, 期望单位向量 (du,dv))
FACE = {
    "N": (0, (0.0, +1.0)),
    "E": (2, (+1.0, 0.0)),
    "S": (4, (0.0, -1.0)),
    "W": (6, (-1.0, 0.0)),
}


def duv(p, q):
    du = p[0] - q[0]
    dv = (p[1] + p[2]) / SQ2 - (q[1] + q[2]) / SQ2
    return du, dv


def gd(p, q):
    du, dv = duv(p, q)
    return math.sqrt(du * du + dv * dv)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,12,14,20,21")
    ap.add_argument("--faces", default="N,E,S,W")
    ap.add_argument("--hold", type=float, default=1.2)
    a = ap.parse_args()
    acts = [int(x) for x in a.acts.split(",") if x.strip()]
    faces = [f.strip() for f in a.faces.split(",") if f.strip()]

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[facing] pid=%s" % rd.pid())
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    for idx in acts:
        print("\n=== %s (act1 %d) ===" % (NAME.get(idx, "?"), idx))
        for fname in faces:
            diridx, expect = FACE[fname]
            R.tap(1024, 88, wait=1.5)
            time.sleep(0.4)
            # 回中，避免贴墙把朝向位移吞掉
            for _ in range(5):
                s = PM.read()["self"]
                if abs(s[0]) < 2.5:
                    break
                PR.move(act, 2 if s[0] < 0 else 6, 0.8)
                time.sleep(0.2)
            PR.move(act, diridx, 0.25)     # 定朝向，位移 ≈0.4 身位
            time.sleep(0.30)
            s0 = PM.read()["self"]
            act.send("act1 %d" % idx)
            time.sleep(a.hold)
            s1 = PM.read()["self"]
            du, dv = duv(s1, s0)
            mag = math.hypot(du, dv)
            if mag < 0.05:
                print("  %s 位移 %.2f（太小，无法判方向）" % (fname, mag))
                continue
            cos = (du * expect[0] + dv * expect[1]) / mag
            ang = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
            tag = ("顺着朝向" if ang < 60 else
                   "反向" if ang > 120 else "侧向")
            print("  %s  位移 %.2f  Δu %+6.2f Δv %+6.2f  与朝向夹角 %5.1f°  %s"
                  % (fname, mag, du, dv, ang, tag))
            time.sleep(0.15)


if __name__ == "__main__":
    main()
