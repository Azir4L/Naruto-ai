# -*- coding: utf-8 -*-
"""dash_near_test —— 量「冲刺型技能在**近距离**能不能命中」（贴脸窗口）。

## 为什么需要这个（2026-11-06）

两批数据互相矛盾：

| 来源 | skill1 起始距离 | 命中率 |
|---|---|---|
| `dash_hit_window.py` 受控实验 | 实测 4.50~6.12 | **100%** |
| `hold_interrupt_test.py` 受控实验 | 实测 4.50~6.30 | **100%** |
| d4 采集（22913 步） | 日志 1.5~2.4（6 次） | **0%** |
| d4 采集 skill3 | 均 2.84 | 20% |

`dash_hit_window.trial()` 有一个盲区：它用 `walk_away()` 拉距离，
第一次探测就按 0.55 s（≈1.9 身位），**最小可达距离只有 1.26，而且目标 <2 时
必然冲过头**（闭环里 `rem` 变负也还是往同一方向走，回不来）。
所以「近距离」从来没被测过 —— 上表前三行全部落在 4.5 以上。

## 假设

冲刺型技能的自位移是 3.2~4.8 身位，判定发生在冲刺**途中**。
如果敌人只有 1.5~2.4 身位，角色可能在判定帧之前就「穿过」了它，
或者起手时目标已经在身后 → 命中窗口是一个**环形带（例如 2.5~6）而不是 0~6**。
若成立，`autoplay` 里的 `DASH_MIN = 0.70` 就是错的，应该抬到窗口下沿。

## 方法（每档独立，锚点 + 闭环定位）

1. 复位（敌人回满血）+ 召唤（敌人贴到我身上）→ 记 `enemy_u = 我此刻的 u`
2. `goto_arm(arm + AIM_SHIFT)`：沿 u 走到「离敌人 arm+0.85 身位」的位置
3. `aim`：按一拍朝敌人的方向键（约 0.26 s ≈ 0.85 身位），兼作转向
4. **重新量距离** `d0`（这才是真正的起手距离）
5. 记 hp0 → 打 → 等 `HOLD` → hp1，命中 = `hp1 < hp0 - 0.002`

与 `dash_hit_window.py` 唯一的区别就是第 2、3 步 —— 距离从「只能拉远」
变成「双向闭环」，于是 0.6~6 全档都能测到。

用法：
    py dash_near_test.py --act 10 --arms 0.6,1.2,2.0,2.8,3.6,4.4 --reps 2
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
from htable import read_pair

HUD_RESET = (1024, 88)
AIM_SHIFT = 0.85        # 一次转向拍大约走近多少身位（实测 0.24~1.02，取中值偏大）
HOLD = 1.5


def goto_u(act, target_u, tries=26):
    """沿 u 闭环走到 target_u（双向），返回实际 u。"""
    for _ in range(tries):
        u = PM.read()["self"][0]
        err = target_u - u
        if abs(err) <= 0.18:
            break
        d = 2 if err > 0 else 6
        hold = min(1.0, max(0.18, abs(err) / 3.4))
        PR.move(act, d, hold)
        time.sleep(0.12)
    return PM.read()["self"][0]


def pick_arm(enemy_u, arm):
    """选一侧放自己，保证不出墙（场地 u ∈ [−7.74, +7.74]）。"""
    for sign in (+1.0, -1.0):
        t = enemy_u + sign * arm
        if abs(t) <= 7.40:
            return sign, t
    return +1.0, enemy_u + arm


def trial(act, arm, act_idx):
    """返回 (起手实测距离, hp0, hp1, 是否命中)。"""
    R.tap(*HUD_RESET, wait=1.5)
    time.sleep(0.5)
    P.summon_enemy()
    time.sleep(0.45)
    enemy_u = PM.read()["self"][0]          # 召唤把敌人放到我身上

    sign, target_u = pick_arm(enemy_u, arm + AIM_SHIFT)
    goto_u(act, target_u)
    face = 2 if enemy_u > PM.read()["self"][0] else 6
    PR.move(act, face, 0.26)                 # 转向 + 顺带走近 AIM_SHIFT
    time.sleep(0.30)
    d0 = abs(PM.read()["self"][0] - enemy_u)

    hs0, ho0, _ = read_pair()
    act.send("act1 %d" % act_idx)
    time.sleep(HOLD)
    hs1, ho1, _ = read_pair()
    return d0, ho0, ho1, (ho1 < ho0 - 0.002)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--arms", default="0.6,1.2,2.0,2.8,3.6,4.4")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[near] pid=%s  act1 %d  reps=%d" % (rd.pid(), a.act, a.reps))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_INF_FIRE, True)

    arms = [float(x) for x in a.arms.split(",") if x.strip()]
    rows = []
    for arm in arms:
        hits = 0
        d0s = []
        for k in range(a.reps):
            d0, h0, h1, ok = trial(act, arm, a.act)
            d0s.append(d0)
            hits += 1 if ok else 0
            print("  act%-2d 目标臂长 %.1f #%d  起手实测 %.2f   hp %.4f -> %.4f   %s"
                  % (a.act, arm, k, d0, h0, h1, "HIT" if ok else "miss"))
        rows.append((sum(d0s) / float(len(d0s)), hits / float(max(1, a.reps))))

    print("\n[near] 汇总（act %d）" % a.act)
    print("  起手实测距离   命中率")
    for d0, rate in rows:
        print("  %8.2f        %4.0f%%" % (d0, rate * 100))
    good = [d for d, r in rows if r >= 0.5]
    bad = [d for d, r in rows if r < 0.5]
    if good:
        print("\n  有效窗口: %.2f ~ %.2f 身位" % (min(good), max(good)))
    if bad:
        print("  窗口外（全部 miss）: %s" % ", ".join("%.2f" % d for d in sorted(bad)))
    near_miss = [d for d, r in rows if r < 0.5 and d < 3.0]
    if near_miss:
        print("\n  ★ 近距离失手：%s 身位 → 说明冲刺型存在「贴脸打空」下沿，"
              "autoplay 的 DASH_MIN=0.70 需要抬到 %.2f 以上"
              % (", ".join("%.2f" % d for d in sorted(near_miss)), max(near_miss) + 0.3))


if __name__ == "__main__":
    main()
