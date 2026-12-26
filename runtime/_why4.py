# -*- coding: utf-8 -*-
"""细化诊断：C_other 那 130 条 still，前一个**非 still** 动作是什么、隔了几拍。

判读目标：区分三种「合法等待」
  ① 前摇硬直（刚放完 skill，_atk_hold = 5/6/9 拍）
  ② 冲刺回补（recov > 0）
  ③ 真·空转（既没硬直也没回补，attack 又可用且在射程内）→ 这才是要修的
"""
import glob
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")

ATTACK_REACH = 2.88
ATK_CD_TICKS = 7
HOLD = {"skill2": 9, "c1c2": 6, "c2a": 6, "attack": 4}
HOLD_DEF = 5


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "cn2b"
    p = sorted(glob.glob(os.path.join(CAP, "teach-*%s*.jsonl" % tag)))[0]
    rows = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    pass
    print("file %s  rows %d" % (os.path.basename(p), len(rows)))

    last_atk = -999
    last_act = None          # (t, aname)
    cats = Counter()
    detail = Counter()
    idle_rows = []
    for r in rows:
        t, nm = r.get("t"), r.get("aname")
        dist = (r.get("loc") or {}).get("dist")
        recov = r.get("recov") or 0
        if nm == "attack":
            last_atk = t
        if nm != "still":
            last_act = (t, nm)
            if not nm.startswith("move"):
                pass
        else:
            d_atk = t - last_atk
            gap_act = (t - last_act[0]) if last_act else 999
            hold_need = HOLD.get(last_act[1], HOLD_DEF) if last_act else 0
            in_reach = (dist is not None and dist <= ATTACK_REACH)
            atk_ready = d_atk >= ATK_CD_TICKS
            if recov > 0:
                cats["1_冲刺回补 recov>0"] += 1
            elif gap_act <= hold_need and last_act and not last_act[1].startswith("move"):
                cats["2_前摇硬直"] += 1
                detail["硬直 %s→%d拍" % (last_act[1], gap_act)] += 1
            elif in_reach and atk_ready:
                cats["3_真空转(attack 可用且在射程)"] += 1
                idle_rows.append((t, dist, last_act[1] if last_act else None, gap_act))
            elif not in_reach:
                cats["4_距离档外(等 CD)"] += 1
            else:
                cats["5_其它"] += 1
                detail["其它 前驱=%s gap=%d dist=%.2f"
                       % (last_act[1] if last_act else "?", gap_act,
                          dist if dist else -1)] += 1

    n = sum(cats.values())
    print("still %d" % n)
    for k in sorted(cats):
        print("  %-28s %4d  %5.1f%%" % (k, cats[k], 100.0 * cats[k] / max(1, n)))
    print("\n前摇硬直前驱 top10：")
    for k, v in detail.most_common(10):
        print("  %-24s %d" % (k, v))
    if idle_rows:
        print("\n★ 真空转明细（前 25 条）：t, dist, 前驱, gap")
        for x in idle_rows[:25]:
            print("   t=%-5s dist=%.2f  前驱=%-8s gap=%s" % x)


if __name__ == "__main__":
    main()
