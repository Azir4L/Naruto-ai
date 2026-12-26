# -*- coding: utf-8 -*-
"""转向窗口扫描：skill3 起手后**第几秒**推摇杆才能真正跨 y 轴？

## 背景

`dash_steer_trace.py` 用固定 `steer_at=0.25` 测 skill3，同一个配置 6 次里
**3 次 v 幅度 2.65、3 次 0.00** —— 说明转向是真实存在的（用户 m41912 说的没错），
但 0.25 s 这个时刻正好踩在窗口边界上，一半中一半不中。

本脚本扫 `steer_at` 从 0.00 到 0.70，每档 3 次，用 `v 幅度 >= 1.0` 判「转向生效」，
找出窗口的上下沿。

## 判据

- `v_amp = max(|v|)` 在轨迹里的峰值。生效 = `v_amp >= 1.0`（不转向恒 0.00）。
- 同时记录伤害，确认转向不会把伤害吃掉（用户强调是「移动攻击」）。
"""
import argparse
import collections
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import dash_steer_trace as DS
import nrtnet
import autoplay as AP


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", default="skill3")
    ap.add_argument("--times", default="0.00,0.05,0.10,0.15,0.20,0.25,0.35,0.50,0.70")
    ap.add_argument("--steer", type=int, default=0)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(3000)
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    rows = []
    try:
        import panel as P
        P.set_switch(P.SW_INF_FIRE, True)
        P.set_switch(P.SW_NO_REGEN, True)
        P.set_switch(P.SW_ENEMY_ATK, False)
        for ts in [float(x) for x in a.times.split(",") if x.strip()]:
            for _ in range(a.reps):
                r, why = DS.one(ex, act, a.act, a.steer, ts, dur=2.0, tgt=1.6)
                if not r:
                    print("  t=%.2f FAIL %s" % (ts, why))
                    continue
                s = DS.analyse(r)
                r.update(s)
                r["req_t"] = ts
                rows.append(r)
                vamp = max(abs(s["v_min"]), abs(s["v_max"]))
                print("  t=%.2f dmg=%-7s v %+.2f..%+.2f  |v|峰 %.2f  u %+.2f..%+.2f"
                      % (ts, r["dmg"], s["v_min"], s["v_max"], vamp, s["u_min"], s["u_max"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 窗口汇总（|v| 峰 >= 1.0 判生效）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[r["req_t"]].append(r)
    for ts in sorted(g):
        xs = g[ts]
        amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
        ok = sum(1 for v in amps if v >= 1.0)
        dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
        print("  t=%.2f  生效 %d/%d  |v|峰 %s  均伤 %.3f"
              % (ts, ok, len(xs), [round(v, 2) for v in amps], dmg))
    out = os.path.join(HERE, "..", "models", "steer_window.json")
    json.dump({"act": a.act, "steer": a.steer, "rows": rows, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
