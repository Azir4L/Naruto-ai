# -*- coding: utf-8 -*-
"""按 obs42[41]（air_lv 0/1/2）细分每招命中率。用「出手前一拍」的 air_lv，避免因果错位。"""
import io, glob, json, os
CAP = os.environ.get("NRT_CAP") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cap")
SKIP = set(["still"] + ["move_%d" % i for i in range(8)])
agg = {}
for p in sorted(glob.glob(os.path.join(CAP, "teach-*.jsonl"))):
    try:
        rows = [json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()]
    except Exception:
        continue
    for i in range(1, len(rows)):
        r = rows[i]
        nm = r.get("aname")
        if not nm or nm in SKIP or not r.get("obs42"):
            continue
        pv = rows[i - 1].get("obs42") or []
        if len(pv) < 42:
            continue
        try:
            lv = int(round(float(pv[41])))
        except Exception:
            continue
        a = agg.setdefault((nm, lv), {"n": 0, "hit": 0, "dmg": 0.0})
        a["n"] += 1
        dm = float(r.get("dmg") or 0.0)
        a["dmg"] += dm
        a["hit"] += (dm > 0.005)
names = sorted(set(k[0] for k in agg))
print("%-8s %-8s %5s %5s %6s %8s" % ("act", "air", "n", "hit", "rate", "per"))
for nm in names:
    for lv in (0, 1, 2):
        a = agg.get((nm, lv))
        if not a:
            continue
        print("%-8s %-8d %5d %5d %6.2f %8.4f"
              % (nm, lv, a["n"], a["hit"], a["hit"] / a["n"], a["dmg"] / a["n"]))
