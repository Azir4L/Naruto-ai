# -*- coding: utf-8 -*-
"""hold_interrupt_test —— 验证「技能前摇期间发 act1 8 会不会打断冲刺型技能」。

## 动机（2026-11-06）

d4 采集（22913 步）里逐招命中率：

    c3a 0.54 / attack 0.36 / c3c2 0.37 / c2a 0.53 / c1a 0.69
    scroll 0.21 / skill3 0.20 / skill1 **0.00**（6 次全 miss）

而 `dash_hit_window.py` 受控实测（同样在训练场、同样召唤贴身、血量为真值）：

    skill1 面向敌人 0 ~ 6.12 身位 **100% 命中**，背向 0%
    skill3 面向敌人 0 ~ 5.94 身位 100% 命中，背向 0%

采集器里 skill1 的 6 次全部落在 dist 1.5~2.4（远在 6.12 之内）却全 miss，
说明「距离」与「朝向」都不是原因，差异只剩**按键时序**：

| | 受控实验 trial() | 采集器 act_once() |
|---|---|---|
| 打之前 | 按方向键 0.26s → **等 0.32s** | 按方向键（一拍）→ **下一拍照打** |
| 打之后 | **等 1.5s，一个键都不发** | 每拍发 `act1 8`（`_atk_hold` 5 拍） |

`autoplay.py` 有一条注释说「前摇期间不许走位，只回中（act1 8）」，
理由是「技能前摇被方向键打断」（早前把 24 次射程内攻击打成只中 5 次的经验）。
但 `act1 8` 本身也是方向指令（松开摇杆 / 回中），对**冲刺型**技能
（位移方向 = 朝向、判定在冲刺途中）可能是真打断。

## 方法

对每个动作 × 每个距离，两组对照，各自独立复位回满血：

* **A 安静组**：定向 → 打 → `sleep(hold)` 期间**一个键都不发**
* **B 打断组**：定向 → 打 → 每 `GAP=0.10s` 发一次 `act1 8`，共 `N_HOLD=5` 次
  → 再 `sleep(hold - 0.5)`（总时长与 A 组相同）

命中 = `ho1 < ho0 - 0.002`（血量真值，`htable.read_pair()`）。

用法：
    py hold_interrupt_test.py                       # 默认 skill1/skill3 × 2.0/4.0
    py hold_interrupt_test.py --acts 10,12,16 --ds 2,4 --reps 3
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R
from dash_hit_window import walk_away
from htable import read_pair

HUD_RESET = (1024, 88)
N_HOLD = 5          # 与 autoplay.act_once() 的 _atk_hold 默认值一致
GAP = 0.10          # 与 10 Hz 拍间隔一致
HOLD = 1.5          # 与 dash_hit_window.trial() 的 hold 一致


def _aim(act, u_summon, u_now):
    """把朝向摆到敌人那一侧（敌人留在 u_summon，我在 u_now）。"""
    toward = 2 if u_summon > u_now else 6
    PR.move(act, toward, 0.26)
    time.sleep(0.32)
    return toward


def trial(act, d, act_idx, interrupt):
    """一次试验 → (实测起始距离, hp0, hp1, 是否命中)。"""
    R.tap(*HUD_RESET, wait=1.5)
    time.sleep(0.5)
    P.summon_enemy()
    time.sleep(0.45)
    u_summon = PM.read()["self"][0]
    walk_away(act, d)
    u_now = PM.read()["self"][0]
    real = abs(u_now - u_summon)
    _aim(act, u_summon, u_now)

    hs0, ho0, _ = read_pair()
    act.send("act1 %d" % act_idx)
    if interrupt:
        for _ in range(N_HOLD):
            time.sleep(GAP)
            act.send("act1 8")
        time.sleep(max(0.0, HOLD - GAP * N_HOLD))
    else:
        time.sleep(HOLD)
    hs1, ho1, _ = read_pair()
    return real, ho0, ho1, (ho1 < ho0 - 0.002)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,12")
    ap.add_argument("--ds", default="2,4")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[holdint] pid=%s  acts=%s  ds=%s  reps=%d" % (rd.pid(), a.acts, a.ds, a.reps))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_INF_FIRE, True)     # 排除 CD 丢包（实测 DROP 62%→0%）

    ds = [float(x) for x in a.ds.split(",") if x.strip()]
    acts = [int(x) for x in a.acts.split(",") if x.strip()]
    rows = []
    for idx in acts:
        for d in ds:
            for interrupt in (False, True):
                hits = 0
                reals = []
                for _ in range(a.reps):
                    real, h0, h1, ok = trial(act, d, idx, interrupt)
                    reals.append(real)
                    hits += 1 if ok else 0
                    print("  act%-2d d=%.1f %s  实测走开 %.2f   hp %.4f -> %.4f   %s"
                          % (idx, d, "打断" if interrupt else "安静", real, h0, h1,
                             "HIT" if ok else "miss"))
                real_avg = sum(reals) / float(len(reals)) if reals else 0.0
                rate = hits / float(max(1, a.reps))
                rows.append((idx, d, interrupt, real_avg, rate))

    print("\n[holdint] 汇总")
    print("  动作   目标d   实测d   安静组   打断组   差值")
    for idx in acts:
        for d in ds:
            q = [r for r in rows if r[0] == idx and r[1] == d]
            if len(q) < 2:
                continue
            quiet = [r for r in q if not r[2]][0]
            brk = [r for r in q if r[2]][0]
            print("  act%-2d  %5.1f   %5.2f   %5.0f%%   %5.0f%%   %+5.0f%%"
                  % (idx, d, quiet[3], quiet[4] * 100, brk[4] * 100,
                     (brk[4] - quiet[4]) * 100))

    q_all = [r[4] for r in rows if not r[2]]
    b_all = [r[4] for r in rows if r[2]]
    if q_all and b_all:
        q_m = sum(q_all) / len(q_all)
        b_m = sum(b_all) / len(b_all)
        print("\n  全部样本：安静组 %.0f%%  vs  打断组 %.0f%%  → %s"
              % (q_m * 100, b_m * 100,
                 "打断确实有害（差值 %.0f 个百分点）" % ((q_m - b_m) * 100)
                 if q_m - b_m >= 0.15 else "差异不显著，_atk_hold 不是命中的瓶颈"))


if __name__ == "__main__":
    main()
