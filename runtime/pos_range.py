#!/usr/bin/env python
"""标定「世界距离 → 是否命中」，用「从复位点走向敌人」的方式扫距离。

为什么不用「传敌」：传敌把对手放到我身上（z 只差 0.16），朝向不对时前向技能会
打空（skill1/2/3 在 dist=0.16 全 miss，而 5 条「划」连招全中 —— 连招会转身）。
所以标定必须让**对手在我正面**：复位后对手固定在 [4.0,-2.0,2.8]，我从 [-3.2,-2.68,1.9]
朝 E 走，逐步接近，每个距离点换一个不撞 CD 的动作。

用法：py pos_range.py [--max 8] [--steps 0.10,0.20,0.30,...]
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pos_mem as PM
import nrt_state as S
import relaunch as R
from nrtnet import ActClient

# 轮流使用，避免撞 CD（skill 类 10~12 s，连招 4.5 s）
ACTS = [1, 17, 2, 19, 3, 18, 20, 21, 1, 17, 2, 19]
HOLD = 0.10      # 每小步的按持时间
WAIT = 1.45


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=float, default=8.0)
    ap.add_argument("--hold", type=float, default=HOLD)
    ap.add_argument("--rounds", type=int, default=1)
    args = ap.parse_args()

    act = ActClient()
    rows = []

    for rnd in range(args.rounds):
        R.tap(1024, 88)
        time.sleep(1.6)
        k = 0
        while True:
            d = PM.read()["dist"]
            if d > args.max:
                break
            idx = ACTS[k % len(ACTS)]
            h0 = hp_opp()
            act.send("act1 %d" % idx)
            time.sleep(WAIT)
            act.send("act1 8")
            time.sleep(0.25)
            h1 = hp_opp()
            dmg = h0 - h1
            rows.append((d, idx, dmg, dmg > 0.002))
            print("dist=%6.2f  act=%-2d dmg=%+.4f  %s"
                  % (d, idx, dmg, "HIT" if dmg > 0.002 else "miss"))
            k += 1
            if k > 60:
                break
            # 靠近一小步
            act.send("act1 2")
            time.sleep(args.hold)
            act.send("act1 8")
            time.sleep(0.30)

    print("\n=== 汇总（按距离排序）===")
    for d, idx, dmg, hit in sorted(rows):
        print("  d=%6.2f act=%-2d %s  dmg=%+.4f" % (d, idx, "HIT " if hit else "miss", dmg))
    hits = [d for d, _i, _g, h in rows if h]
    miss = [d for d, _i, _g, h in rows if not h]
    if hits:
        print("\n最远的命中: %.2f" % max(hits))
    if miss:
        print("最近的未命中: %.2f" % min(miss))
    if hits and miss and max(hits) < min(miss):
        print("=> 干净分界，HIT_RANGE = %.2f" % ((max(hits) + min(miss)) / 2.0))
    elif hits:
        print("=> 只有命中样本，建议 HIT_RANGE = %.2f" % max(hits))


if __name__ == "__main__":
    main()
