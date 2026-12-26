# -*- coding: utf-8 -*-
"""_rg7.py —— move 拍位移 vs |y-z|（是否浮空）的相关性"""
import glob, io, json, math, os
from collections import Counter
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
rows = []
for f in sorted(glob.glob(os.path.join(CAP, "teach-1109-*-gap50.jsonl"))):
    for ln in io.open(f, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if ln:
            try: rows.append(json.loads(ln))
            except Exception: pass

def S(r):
    return (r.get("loc") or {}).get("self")

buckets = {}   # (浮空?) -> [移动, 不动]
for i in range(1, len(rows)):
    a = rows[i].get("aname") or ""
    if not a.startswith("move_"): continue
    p0, p1 = S(rows[i-1]), S(rows[i])
    if not p0 or not p1: continue
    d = math.sqrt(sum((p1[k]-p0[k])**2 for k in range(3)))
    yz = abs(p0[1]-p0[2])
    air = yz > 0.35
    b = buckets.setdefault(air, [0, 0])
    if d >= 0.06: b[0] += 1
    else: b[1] += 1

print("%-14s %8s %8s %8s" % ("姿态", "移动", "不动", "位移率"))
for air in sorted(buckets):
    mv, st = buckets[air]
    lbl = "浮空(|y-z|>0.35)" if air else "站立"
    print("%-14s %8d %8d %7.1f%%" % (lbl, mv, st, 100.0*mv/max(1,mv+st)))

# 站立状态下，位移率是多少？
mv = buckets.get(False, [0,0])
print("\n★ 站立时位移率 %.1f%%（%d/%d）" % (100.0*mv[0]/max(1,sum(mv)), mv[0], sum(mv)))

# still 拍里有多少是浮空
still_air = 0; still_n = 0
for r in rows:
    if (r.get("aname") or "") == "still":
        still_n += 1
        p = S(r)
        if p and abs(p[1]-p[2]) > 0.35: still_air += 1
print("still 拍 %d，其中浮空 %d (%.1f%%)" % (still_n, still_air, 100.0*still_air/max(1,still_n)))
