#!/usr/bin/env python
"""技能有效范围 + 受击框标定（全程读内存，不用视觉）。

## 原理
`pos_mem` 已经能读到 self / opp 的世界坐标（Unity Transform，1.0 ≈ 1 身位）：
    x ∈ [-8, +8]  场地横向（10 身位）
    y ∈ [-2.7,-0.7] 高度
    z ∈ [-3.5, +3.0] 纵深（4 身位）
复位后 opp 固定，self 在起点，两者相距约 7.2 身位。朝 opp 走（E）就能扫过
全部距离 → 每个距离点放一个技能，用血量内存判断命中 → 得到「最远命中距离」。

## 为什么要轮换技能
skill1 CD 12s、skill2 10s、skill3 12s，连招 4.5s。连着放同一个技能会被 CD 吞掉。
这里每个距离点用不同的动作，且每轮循环都复位（复位会清 CD）。

## 输出
    models/range_cal.json
    {
      "skills": {"skill1": {"max_hit": 3.8, "min_miss": 4.1, "samples": [...]}},
      "hitbox": {"x_half": 0.9, "z_half": 0.35}    # 由横向/纵深扫描推出
    }

用法：
    py range_cal.py --acts 10,11,12,17,18,19,20,21
    py range_cal.py --acts 10 --step 0.35
    py range_cal.py --axis z            # 沿纵深扫（测侧向容差）
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pos_mem as PM
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

OUT = os.path.join(HERE, "..", "models", "range_cal.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

HIT_EPS = 0.0015     # 血量 int32 抖动约 0.0004，低于这个一律当噪声


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def pos():
    return PM.read()


def reset_fresh():
    R.tap(*P.HUD_RESET)
    time.sleep(1.9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,11,12,17,18,19,20,21")
    ap.add_argument("--step", type=float, default=0.35, help="每步走多远（世界单位 × 0.1 秒×系数）")
    ap.add_argument("--hold", type=float, default=0.10, help="每步按键保持时间（秒）")
    ap.add_argument("--max-dist", type=float, default=8.0)
    ap.add_argument("--wait", type=float, default=1.55, help="技能生效等待（秒）")
    ap.add_argument("--axis", default="x", choices=["x", "z"])
    args = ap.parse_args()

    acts = [int(x) for x in args.acts.split(",") if x.strip()]
    act = ActClient()
    data = {}

    # 先量一下「按 hold 秒走多远」，用来把目标距离换算成步数
    reset_fresh()
    p0 = pos()
    act.send("act1 2")          # E
    time.sleep(args.hold)
    act.send("act1 8")
    time.sleep(0.30)
    p1 = pos()
    per_step = abs(p1["self"][0] - p0["self"][0])
    print("每步位移 %.3f 世界单位（hold=%.2fs）" % (per_step, args.hold))
    if per_step < 0.02:
        raise SystemExit("推不动，先查 nrtact")

    for idx in acts:
        name = NAMES.get(idx, "act%d" % idx)
        print("\n=== %s (act1 %d) ===" % (name, idx))
        samples = []
        reset_fresh()
        c = ActClient()
        # 一进来就在最近距离，先打一次确认技能本身有效
        d = pos()["dist"]
        h0 = hp_opp()
        c.send("act1 %d" % idx)
        time.sleep(args.wait)
        c.send("act1 8")
        time.sleep(0.25)
        h1 = hp_opp()
        dmg = h0 - h1
        samples.append({"d": round(d, 3), "dmg": round(dmg, 4), "hit": dmg > HIT_EPS})
        print("  起手 d=%.2f dmg=%+.4f %s" % (d, dmg, "HIT" if dmg > HIT_EPS else "miss"))

        # 然后逐步走远，每次复位后走到目标距离再打（避开 CD）
        for k in range(1, 26):
            target = k * args.step
            if target > args.max_dist:
                break
            reset_fresh()
            # 复位后 self 在 [-3.2,...,1.9]，opp 在 [4.0,...,2.8]，相距 ~7.26
            cur = pos()["dist"]
            need = max(0.0, cur - target)
            n = int(round(need / max(per_step, 1e-3)))
            for _ in range(n):
                c.send("act1 2" if args.axis == "x" else "act1 0")
                time.sleep(args.hold)
                c.send("act1 8")
                time.sleep(0.16)
            d = pos()["dist"]
            h0 = hp_opp()
            c.send("act1 %d" % idx)
            time.sleep(args.wait)
            c.send("act1 8")
            time.sleep(0.25)
            h1 = hp_opp()
            dmg = h0 - h1
            hit = dmg > HIT_EPS
            samples.append({"d": round(d, 3), "dmg": round(dmg, 4), "hit": hit})
            print("  d=%.2f  dmg=%+.4f  %s" % (d, dmg, "HIT" if hit else "miss"))
            if not hit and d > 2.0 and any(s["hit"] for s in samples[:3]):
                break
        hits = [s["d"] for s in samples if s["hit"]]
        miss = [s["d"] for s in samples if not s["hit"]]
        data[name] = {
            "max_hit": max(hits) if hits else None,
            "min_miss": min(miss) if miss else None,
            "samples": samples,
        }
        print("  => 最远命中 %.2f / 最近未命中 %s"
              % (data[name]["max_hit"] or -1,
                 ("%.2f" % data[name]["min_miss"]) if data[name]["min_miss"] else "-"))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("\n-> %s" % OUT)
    print("\n=== 汇总 ===")
    for k, v in data.items():
        print("  %-7s 最远命中 %s  最近未命中 %s"
              % (k, ("%.2f" % v["max_hit"]) if v["max_hit"] else "-",
                 ("%.2f" % v["min_miss"]) if v["min_miss"] else "-"))


if __name__ == "__main__":
    main()
