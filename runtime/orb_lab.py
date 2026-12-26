#!/usr/bin/env python
"""
orb_lab.py —— 奥义点状态的可靠切换原语（受击检测后才按替身）

用户指出的问题
--------------
「有时候你没在受到攻击的时候点替身，导致替身没触发」——旧代码是
「开敌人攻击 → 死等 2 秒 → 点替身」，如果那 2 秒里敌人没打中我，
替身按钮根本没出现，点了等于点空白，奥义点 4 一直不掉。

修法
----
用内存读我方血量（1 ms），**轮询到我方掉血的那一刻**再按替身。
命中判定到扣血写回内存约 30 ms 内，按键下发 0.04 ms，整个反应链 < 50 ms，
远快于替身窗口（受击后约 1.5 s）。

API
---
    from orb_lab import take_hit, sub_on_hit, to_orbs, orbs_now, hit_once
    to_orbs(act, 3)     # 稳定把奥义点降到 3
    to_orbs(act, 4)     # 稳定把奥义点升到 4（拉过来打一技能）
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import orbs_hud as O
import panel as P
import relaunch as R
import nrt_state

SUB_CD = 15.0           # 替身 CD 归一化分母（nrt_actions.CD[SUB]，2026-11-12 修）
_SUB_LAST = [0.0]


def orbs_now():
    return int(O.orbs(R.grab()))


def self_ratio():
    st = nrt_state.read(validate=False, with_orbs=False)
    return st["self"]["ratio"], st["pid"]


def wait_hit(timeout=6.0, eps=0.0008, base=None):
    """等到我方血量真正下降（= 被命中）。返回 True/False。"""
    b = base if base is not None else self_ratio()[0]
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = self_ratio()[0]
        if v <= b - eps:
            return True
        time.sleep(0.004)
    return False


def sub_on_hit(act, wait_cd=True, timeout=6.0):
    """开敌人攻击 -> 等真被命中 -> 立刻点替身。返回是否按下。"""
    if wait_cd:
        d = SUB_CD - (time.time() - _SUB_LAST[0])
        if d > 0:
            time.sleep(d + 0.2)
    P.set_switch(P.SW_ENEMY_ATK, True)
    pressed = False
    try:
        for _ in range(3):
            if wait_hit(timeout=timeout):
                act.tap("sub")
                _SUB_LAST[0] = time.time()
                pressed = True
                break
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
    time.sleep(0.35)
    return pressed


def hit_once(act):
    """把敌人拉到身边，打一技能（命中 +1 奥义点）。"""
    P.summon_enemy()
    time.sleep(0.45)
    act.tap("skill1")
    time.sleep(1.3)


def to_orbs(act, want, tries=10, verbose=True):
    """把奥义点调到 want（0..4）。返回实际值。"""
    want = max(0, min(4, int(want)))
    for i in range(tries):
        cur = orbs_now()
        if verbose:
            print("    orbs=%d (目标 %d) try%d" % (cur, want, i), flush=True)
        if cur == want:
            return cur
        if cur > want:
            if not sub_on_hit(act):
                if verbose:
                    print("    没等到受击，继续等", flush=True)
                continue
        else:
            hit_once(act)
        time.sleep(0.15)
    cur = orbs_now()
    if verbose:
        print("    最终 orbs=%d" % cur, flush=True)
    return cur


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", type=int, default=-1)
    ap.add_argument("--bench", type=int, default=0, help="连续测 N 次 4->3 的成功率")
    args = ap.parse_args()

    from nrt_rollout import Act
    act = Act()
    print("start orbs", orbs_now(), flush=True)
    if args.bench:
        ok = 0
        for i in range(args.bench):
            R.tap(*P.HUD_RESET)
            time.sleep(1.1)
            a = orbs_now()
            if a != 4:
                to_orbs(act, 4)
            p = sub_on_hit(act)
            time.sleep(0.25)
            b = orbs_now()
            good = (b == 3)
            ok += good
            print("  #%d pressed=%s %d -> %d  %s" % (i, p, 4, b, "OK" if good else "FAIL"), flush=True)
        print("成功率 %d/%d" % (ok, args.bench))
    if args.to >= 0:
        print("to_orbs ->", to_orbs(act, args.to))
    act.close()


if __name__ == "__main__":
    main()
