# -*- coding: utf-8 -*-
"""action_drop_rate —— 量化「技能按了但没反应」（DROP）的发生率与间隔的关系。

## 为什么这件事重要
`action_dash_probe3.py` 里 skill1 三发有 1~2 发 Δ=0.00（角色完全没动）。
如果采集器按 10 Hz 连按技能，其中相当一部分是 DROP，那么：
  * 数据里混入大量「按了没反应」的样本 → 标签本身就带噪声；
  * 这解释了 `H(action|state)` 可解释信息量只有 0.285 bit 的一部分——
    不是状态预测不了动作，而是**动作本来就没生效**。

## 本脚本
按固定间隔 `gap` 连打 N 发 skill1，每发都读 self 判 |Δ|>0.15 是否生效，
统计 DROP 率。间隔取 0.4 / 0.8 / 1.2 / 2.0 / 3.0 s，各 8 发。

判读：DROP 率随间隔单调下降 → 存在「招式后锁定/短 CD」，采集器必须按这个间隔节流；
      各间隔 DROP 率都高 → 是输入通道问题（摇杆与技能的触点冲突），要查 nrtact。

用法：py action_drop_rate.py [--act 10] [--n 8]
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
GAPS = [0.4, 0.8, 1.2, 2.0, 3.0]


def uv(p):
    return p[0], (p[1] + p[2]) / SQ2


def recenter(act, lim=1.6, tries=12):
    for _ in range(tries):
        u, _v = uv(PM.read()["self"])
        if abs(u) < lim:
            return PM.read()["self"]
        PR.move(act, 6 if u > 0 else 2, min(1.8, max(0.24, abs(u) / 3.4)))
        time.sleep(0.20)
    return PM.read()["self"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--inf", type=int, default=1,
                    help="1=开无尽火力（技能不进 CD，杜绝 CD 未就绪造成的假 DROP）")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[drop] pid=%s  act1 %d  n=%d/gap  inf_fire=%d" % (rd.pid(), a.act, a.n, a.inf))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_INF_FIRE, bool(a.inf))
    print("  [drop] 无尽火力=%s（这样 DROP 只可能来自输入层，不会再被 CD 污染）"
          % ("开" if P.is_on(P.SW_INF_FIRE) else "关"))

    table = []
    for gap in GAPS:
        ok = drop = 0
        for k in range(a.n):
            recenter(act)
            PR.move(act, 2, 0.26)             # 统一朝 E（+u），冲 4.82 不撞墙
            time.sleep(0.30)
            s0 = PM.read()["self"]
            u0, v0 = uv(s0)
            act.send("act1 %d" % a.act)
            time.sleep(gap)
            s1 = PM.read()["self"]
            u1, v1 = uv(s1)
            if math.hypot(u1 - u0, v1 - v0) > 0.15:
                ok += 1
            else:
                drop += 1
            time.sleep(max(0.0, 1.2 - gap) + 0.10)
        rate = drop / float(a.n)
        table.append((gap, ok, drop, rate))
        print("  gap %.1fs  OK %d  DROP %d  DROP率 %.0f%%" % (gap, ok, drop, rate * 100))

    print("\n[drop] 汇总")
    for gap, ok, drop, rate in table:
        print("  gap %.1fs  DROP率 %5.1f%%" % (gap, rate * 100))
    best = min(table, key=lambda r: r[3])
    print("\n  最优间隔 %.1fs（DROP率 %.0f%%）→ 采集器动作下发节流下限" % (best[0], best[3] * 100))


if __name__ == "__main__":
    main()
