# -*- coding: utf-8 -*-
"""cd_measure —— 用血量真值量「同一个技能两次可用之间的真实间隔」。

## 为什么必须量（2026-11-06）

`autoplay.COOLDOWN` 里写的是 `skill1 0.60 / skill3 1.20 / scroll 1.50`，
全都远小于游戏真实 CD（skill1 12 s、skill2 10 s）。这份表的本意只是
「同一拍别狂按同一个键」，但它比真实 CD 小 20 倍，于是采集器会
**在 CD 未就绪时不断按键** → 技能动画被吞 → 血一滴不掉 → 记成 miss。

d4 采集（22913 步）的旁证（按「距上次同一个动作的间隔」分桶统计命中率）：

    scroll  <1s 0/11(0.00)  1-3s 17/126(0.13)  3-8s 16/114(0.14)  8-20s 23/72(0.32)  >=20s 15/19(0.79)
    c2a     <1s 1/13(0.08)  1-3s  6/8 (0.75)   3-8s  8/17(0.47)   8-20s  9/17(0.53)  >=20s 20/28(0.71)
    skill1  <1s 0/5 (0.00)
    skill3  <1s 4/11(0.36)  1-3s 15/72(0.21)  3-8s 28/150(0.19)  8-20s 13/69(0.19)  >=20s 3/12(0.25)

`scroll`/`c2a` 是干净的上坡（典型 CD 曲线），`skill3` 是平的
（它的低命中是另一个原因，见 `dash_near_test.py` 的近距离窗口）。

## 方法

固定「贴脸 + 面向敌人」这一个最优条件，只变间隔：

    复位 → 召唤 → 定向 → 打第一发（必然命中）→ 等 gap → 再打一发 → 判命中

第二发命中 ⇒ CD 已就绪。对每个 gap 重复 `--reps` 次，取命中率 ≥50%
的最小 gap 当 CD 下界。`--sw inf` 组开着「无尽火力」做对照，应当全档命中。

用法：
    py cd_measure.py --act 10 --gaps 0.5,1,2,3,5,8,12
    py cd_measure.py --act 10 --gaps 0.5,3 --sw inf     # 对照：无 CD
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
from dash_near_test import goto_u
from htable import read_pair

HUD_RESET = (1024, 88)
AIM = 0.85
SETTLE = 2.0    # 第一发尾段伤害结清的固定等待（见 one() 里的注释）


def one(act, gap, act_idx):
    """返回 (第一发命中, 第二发命中)。"""
    R.tap(*HUD_RESET, wait=1.5)
    time.sleep(0.5)
    P.summon_enemy()
    time.sleep(0.45)
    enemy_u = PM.read()["self"][0]
    target = enemy_u + AIM          # 站在敌人旁边 0.85 身位（近身窗口内）
    if abs(target) > 7.40:
        target = enemy_u - AIM
    goto_u(act, target)
    face = 2 if enemy_u > PM.read()["self"][0] else 6
    PR.move(act, face, 0.26)
    time.sleep(0.28)

    hs0, ho0, _ = read_pair()
    act.send("act1 %d" % act_idx)
    time.sleep(1.5)
    hs1, ho1, _ = read_pair()
    ok1 = ho1 < ho0 - 0.002

    # ★★★ 2026-11-06 关键修正：必须再等 SETTLE 让第一发**尾段伤害**结清。
    # 首版没有这一段，于是 gap=0.5 时读到的是第一发的后续结算，
    # 被误判成「第二发命中」→ 曲线变成 0.5/1/2 中、4/8 不中、12 中 的非单调形状。
    # skill1 实测有两段伤害（0.35~0.70s），长间隔下这段早已结清、短间隔下还在扣，
    # 所以「短间隔命中」纯属污染。加固定 SETTLE 后 gap 才是真正的自变量。
    time.sleep(SETTLE)
    time.sleep(max(0.0, gap - 1.5))
    hs2, ho2, _ = read_pair()
    act.send("act1 %d" % act_idx)
    time.sleep(1.5)
    hs3, ho3, _ = read_pair()
    ok2 = ho3 < ho2 - 0.002
    return ok1, ok2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--gaps", default="0.5,1,2,3,5,8,12")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--sw", default="off", choices=["off", "inf"])
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[cd] pid=%s  act1 %d  reps=%d  无尽火力=%s" % (rd.pid(), a.act, a.reps, a.sw))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_INF_FIRE, a.sw == "inf")

    gaps = [float(x) for x in a.gaps.split(",") if x.strip()]
    rows = []
    for gap in gaps:
        ok1 = ok2 = 0
        for _ in range(a.reps):
            o1, o2 = one(act, gap, a.act)
            ok1 += 1 if o1 else 0
            ok2 += 1 if o2 else 0
            print("  act%-2d gap=%5.1fs  第一发 %s   第二发 %s"
                  % (a.act, gap, "HIT" if o1 else "miss", "HIT" if o2 else "miss"))
        rows.append((gap, ok1 / float(max(1, a.reps)), ok2 / float(max(1, a.reps))))

    print("\n[cd] 汇总（act %d, 无尽火力=%s）" % (a.act, a.sw))
    print("  间隔(s)   第一发命中   第二发命中")
    for gap, r1, r2 in rows:
        print("  %6.1f      %5.0f%%       %5.0f%%" % (gap, r1 * 100, r2 * 100))
    ready = [g for g, _, r2 in rows if r2 >= 0.5]
    if ready:
        print("\n  → CD 下界 ≈ **%.1f s**（这是第二发开始稳定命中的最小间隔）" % min(ready))
    else:
        print("\n  → 所有间隔下第二发都不中，可能不是 CD 问题（检查朝向/距离）")


if __name__ == "__main__":
    main()
