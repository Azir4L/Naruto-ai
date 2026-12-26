# -*- coding: utf-8 -*-
"""_rg6.py —— 采集器里 move 拍位移=0 的时刻，看是「出招锁定」还是「真的没发方向」"""
import glob, io, json, math, os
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

# 统计：move 拍位移=0 时，前面 6 拍内出现过哪些动作
from collections import Counter
c_before = Counter()
c_none = 0
c_ok = 0
for i in range(1, len(rows)):
    a = rows[i].get("aname") or ""
    if not a.startswith("move_"): continue
    p0, p1 = S(rows[i-1]), S(rows[i])
    if not p0 or not p1:
        continue
    d = math.sqrt(sum((p1[k]-p0[k])**2 for k in range(3)))
    if d >= 0.06:
        c_ok += 1
        continue
    # 没动：看前 8 拍
    found = None
    for k in range(i-1, max(-1, i-9), -1):
        nm = rows[k].get("aname") or ""
        if not nm.startswith("move_"):
            found = nm; break
    for k in range(i-1, max(-1, i-9), -1):
        nm = rows[k].get("aname") or ""
        c_before[nm] += 1
    if found is None:
        c_none += 1
print("move 动了 %d 没动 %d" % (c_ok, len([1]) and sum(1 for _ in [0])))
print("没动的前 8 拍里出现过的动作（计数）：")
for nm, n in c_before.most_common(20):
    print("   %-10s %d" % (nm, n))
