# -*- coding: utf-8 -*-
"""_an24 -- 定位 ambient（未归因）伤害的来源：看每次 dd 发生时窗口里有什么。"""
import json, os, sys, collections

P = sys.argv[1] if len(sys.argv) > 1 else os.path.join("..", ".cap", "teach-1108-162823-dps3.jsonl")
rows = []
with open(P, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line:
            rows.append(json.loads(line))

LAG_MIN, LAG_MAX = 2, 13
LAG_MIN_OF = {"attack": 0}
LAG_MAX_OF = {"attack": 34}
HIT_EPS = 0.0015


def is_attack(a):
    return bool(a) and a != "still" and not a.startswith("move_")


amb = []
agg = collections.Counter()
for i, r in enumerate(rows):
    if i == 0:
        continue
    prev = rows[i - 1].get("hp_o")
    o2 = r.get("hp_o")
    if prev is None or o2 is None:
        continue
    if o2 > prev + 0.02:
        continue
    dd = prev - o2
    if dd <= HIT_EPS:
        continue
    t = r.get("t")
    best = None
    info = []
    for k in range(i - 1, max(-1, i - 60), -1):
        q = rows[k]
        if q.get("ep") != r.get("ep"):
            break
        age = t - q.get("t")
        an = q.get("aname") or ""
        if age > 34:
            break
        info.append((age, an))
        if not is_attack(an):
            continue
        lo = LAG_MIN_OF.get(an, LAG_MIN)
        hi = LAG_MAX_OF.get(an, LAG_MAX)
        if age < lo or age > hi:
            continue
        best = (age, an)
        break
    if best is None:
        # 找最近的一个攻击动作（不管窗口）
        near = next((x for x in info if is_attack(x[1])), None)
        amb.append((r.get("t"), round(dd, 4), r.get("ep"), near, len(info)))
        agg[near[1] if near else "NONE"] += 1
print("ambient events", len(amb), "sum", round(sum(x[1] for x in amb), 4))
print("nearest-attack histogram:", dict(agg))
print()
print("%6s %9s %4s %20s" % ("t", "dd", "ep", "nearest(age,aname)"))
for x in amb[:40]:
    print("%6s %9.4f %4s %20s" % (x[0], x[1], x[2], str(x[3])))
