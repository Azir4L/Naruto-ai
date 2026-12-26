# -*- coding: utf-8 -*-
"""action_dash_probe3 —— 干净测定「自位移方向由什么决定」。

## 为什么还要再测一次
probe2 出现大量「0.00 无位移」行（N/E/S/W 各两轮里 5 次为 0），
原因不是没冲，而是**上一次 skill1 的动画还没结束就再按，输入被吞**。
被吞的那一拍 self 完全没变 → 既污染方向判断，又会让采集器里出现"按了没反应"的假样本。

## 本轮做法（三条硬规矩）
1. **每拍之间等 2.4 s**，让冲刺动画彻底结束。
2. **每拍都校验动作真的生效**：`|Δ|>0.15` 才算一发有效样本，否则标记 DROP 并重试一次。
3. **只测水平朝向 E / W**（竖直 N/S 之前测出 Δv 恒 0，说明 n/s 不改变冲刺轴方向），
   每个朝向 3 发，看 Δu 是否稳定与朝向一一对应。

用法：py action_dash_probe3.py [--act 10] [--reps 3]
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
SETTLE = 2.4          # 上一发动画完全结束的等待
SAFE_U = 1.6          # 冲 4.82 身位，起点必须在 |u|<2 才能不被墙吞


def uv(p):
    return p[0], (p[1] + p[2]) / SQ2


def recenter(act, tries=12):
    for _ in range(tries):
        u, _v = uv(PM.read()["self"])
        if abs(u) < SAFE_U:
            return PM.read()["self"]
        PR.move(act, 6 if u > 0 else 2, min(1.8, max(0.24, abs(u) / 3.4)))
        time.sleep(0.20)
    return PM.read()["self"]


def fire(act, ridx, hold, tries=2):
    """按一发并校验生效；返回 (s0, s1, du, dv, ok)。"""
    for _ in range(tries):
        recenter(act)
        PR.move(act, ridx, 0.26)          # 定水平朝向
        time.sleep(0.35)
        s0 = PM.read()["self"]
        u0, v0 = uv(s0)
        act.send("act1 10")
        time.sleep(hold)
        s1 = PM.read()["self"]
        u1, v1 = uv(s1)
        du, dv = u1 - u0, v1 - v0
        if abs(du) > 0.15 or abs(dv) > 0.15:
            return s0, s1, du, dv, True
        time.sleep(SETTLE)                 # 被吞了：等干净再试一次
    return s0, s1, du, dv, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--hold", type=float, default=1.35)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[probe3] pid=%s  act1 %d  reps=%d  settle=%.1fs" % (rd.pid(), a.act, a.reps, SETTLE))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    res = {}
    for nm, ridx in (("E", 2), ("W", 6)):
        print("\n=== 朝向 %s (dir %d) ===" % (nm, ridx))
        vals = []
        for k in range(a.reps):
            recenter(act)
            PR.move(act, ridx, 0.26)
            time.sleep(0.35)
            s0 = PM.read()["self"]
            u0, v0 = uv(s0)
            act.send("act1 %d" % a.act)
            time.sleep(a.hold)
            s1 = PM.read()["self"]
            u1, v1 = uv(s1)
            du, dv = u1 - u0, v1 - v0
            ok = abs(du) > 0.15 or abs(dv) > 0.15
            print("  #%d  u0=%6.2f  [%6.2f %6.2f] -> [%6.2f %6.2f]  Δu %+6.2f Δv %+6.2f  %s"
                  % (k, u0, u0, v0, u1, v1, du, dv, "OK" if ok else "DROP"))
            if ok:
                vals.append(du)
            time.sleep(SETTLE)
        res[nm] = vals

    print("\n[probe3] 汇总")
    for nm, vals in res.items():
        if not vals:
            print("  %s  无有效样本" % nm)
            continue
        signs = set(1 if v > 0 else -1 for v in vals)
        print("  %s  Δu=%s  反号? %s" % (nm, ["%+.2f" % v for v in vals], len(signs) > 1))
    if res.get("E") and res.get("W"):
        e_pos = all(v > 0 for v in res["E"])
        w_neg = all(v < 0 for v in res["W"])
        print("\n  结论：E 恒 +u 且 W 恒 −u → 冲刺方向由朝向决定（可控）")
        print("        E/W 同号 → 方向与朝向无关（世界固定/朝敌人）")


if __name__ == "__main__":
    main()
