"""
probe_energy.py —— 标定「能量条驱动」的技能可用性

侠隐佐助：能量两格，随时间恢复、命中回能；技能消耗能量。
二技能没有固定 CD（用户确认），完全取决于能量条 → 必须用 chakra_self 判定。

本脚本按时间线采样 chakra_self / 各按钮特征，并打出能量消耗与回充速率。

    py probe_energy.py --plan "3:11,10:10,16:11" --seconds 24
      3.0s 按 act1 11（skill2）
     10.0s 按 act1 10（skill1）
     16.0s 按 act1 11（skill2）
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nrtnet import ActClient, CapClient
import nrt_actions as A
import nrt_obs


def parse_plan(s):
    out = []
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        t, a = part.split(":")
        out.append((float(t), int(a)))
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="3:11,10:10,16:11")
    ap.add_argument("--seconds", type=float, default=24.0)
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "models", "energy_probe.json"))
    a = ap.parse_args()

    plan = parse_plan(a.plan)
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}x{c}  plan={plan}")

    act.send("act1 8")
    t0 = time.time()
    rows = []
    pend = list(plan)
    while True:
        now = time.time() - t0
        if now > a.seconds:
            break
        if pend and now >= pend[0][0]:
            t_press, act_idx = pend.pop(0)
            act.send(f"act1 {act_idx}")
            print(f"  >> t={now:5.2f}  sent act1 {act_idx} ({A.name_of(act_idx)})")
        ts, fr = cap.next_frame()
        ch = ex.chakra_self(fr)
        sat1, g1, y1 = ex.btn_features(fr, "skill1")
        sat2, g2, y2 = ex.btn_features(fr, "skill2")
        sat3, g3, y3 = ex.btn_features(fr, "skill3")
        rows.append(dict(t=round(time.time() - t0, 2), chakra=float(ch),
                         s1=float(sat1 or 0), g1=float(g1 or 0),
                         s2=float(sat2 or 0), g2=float(g2 or 0),
                         s3=float(sat3 or 0), g3=float(g3 or 0)))

    for name, key in (("chakra", "chakra"), ("skill1.sat", "s1"),
                      ("skill1.grey", "g1"), ("skill2.sat", "s2"),
                      ("skill2.grey", "g2"), ("skill3.sat", "s3"),
                      ("skill3.grey", "g3")):
        vals = [r[key] for r in rows]
        bar = " ".join(f"{v:.2f}" for v in vals[::4])
        print(f"\n{name}\n  {bar}")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    import json
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    print(f"\nsaved -> {a.out}  ({len(rows)} samples)")


if __name__ == "__main__":
    main()
