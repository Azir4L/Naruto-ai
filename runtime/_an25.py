# -*- coding: utf-8 -*-
"""_an25 -- 扫「非平A招式」的归因窗口上限，找截断最轻又不互相抢账的值。

已知血量真值（runtime/hold_probe.py + models/hold_probe.json，贴脸单发）：
    skill1 0.126  skill3 0.120  c3a 0.062~0.141  c1c2 0.050  scroll 0.102
    ult_a 0.116~0.178  ult_c 0.111~0.228  c1La 0.114  c3c2 0.110  c1a 0.120
日志里的 per_attempt 若远低于这些，就是被窗口截断了。
"""
import glob, json, os, collections

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
HIT_EPS = 0.0015
ATK_MIN, ATK_MAX = 0, 34


def is_attack(a):
    return bool(a) and a != "still" and not a.startswith("move_")


files = [p for p in sorted(glob.glob(os.path.join(CAP, "teach-*.jsonl")))
         if not p.endswith("-reattr.jsonl")]
eps = []
for p in files:
    cur = None
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            row = (r.get("t"), r.get("hp_o"), r.get("aname"))
            e = (p, r.get("ep"))
            if cur is None or cur[0] != e:
                cur = (e, [])
                eps.append(cur)
            cur[1].append(row)
print("eps", len(eps))

SK = ["skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a",
      "scroll", "ult_a", "ult_b", "ult_c", "c1La", "c3La"]

tries = collections.Counter()
for _e, rows in eps:
    for (_t, _o, an) in rows:
        if is_attack(an):
            tries[an] += 1


def run(smax):
    agg = collections.defaultdict(lambda: [0.0])
    amb = 0.0
    attr = 0.0
    for _e, rows in eps:
        pend = []
        prev = None
        for (t, o2, an) in rows:
            if prev is not None and o2 is not None and o2 <= prev + 0.02:
                dd = prev - o2
                if dd > HIT_EPS:
                    best = None
                    for k in range(len(pend) - 1, -1, -1):
                        age = t - pend[k][0]
                        if age > max(ATK_MAX, smax):
                            break
                        a2 = pend[k][1]
                        if not is_attack(a2):
                            continue
                        lo, hi = (ATK_MIN, ATK_MAX) if a2 == "attack" else (2, smax)
                        if age < lo or age > hi:
                            continue
                        best = k
                        break
                    if best is None:
                        amb += dd
                    else:
                        attr += dd
                        agg[pend[best][1]][0] += dd
            prev = o2 if o2 is not None else prev
            while pend and (t - pend[0][0]) > max(ATK_MAX, smax):
                pend.pop(0)
            pend.append((t, an))
    return agg, amb, attr


print("\n%-7s %8s %8s %8s" % ("smax", "attr", "ambient", "amb%"))
res = {}
for sm in (13, 16, 20, 24, 30, 40):
    agg, amb, attr = run(sm)
    res[sm] = agg
    print("%-7d %8.2f %8.2f %7.1f%%" % (sm, attr, amb, 100 * amb / max(attr + amb, 1e-9)))

print()
print("%-7s %6s" % ("skill", "tries") + "".join("%10s" % ("s=%d" % s) for s in (13, 16, 20, 24, 30, 40)))
for nm in SK:
    line = "%-7s %6d" % (nm, tries.get(nm, 0))
    for sm in (13, 16, 20, 24, 30, 40):
        c = res[sm].get(nm)
        line += "%10s" % ("-" if not c else "%.4f" % (c[0] / max(tries.get(nm, 1), 1)))
    print(line)
