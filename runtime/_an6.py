# -*- coding: utf-8 -*-
"""分析一批 teach 日志：逐招命中、still 归因、位置质量、空气判级、未归因。"""
import io, json, glob, os, sys
from collections import Counter, defaultdict

def load(p):
    rows = []
    with io.open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                pass
    return rows

def main(pats):
    files = []
    for pat in pats:
        files.extend(sorted(glob.glob(pat)))
    files = sorted(set(files))
    print("文件 %d 个" % len(files))
    tot = Counter()
    acts = defaultdict(lambda: {"n": 0, "hit": 0, "dmg": 0.0, "dist": []})
    whys = Counter()
    poswhy = Counter()
    airs = Counter()
    dmg_sum = 0.0
    ambient = 0.0
    hpbad = 0
    for p in files:
        rows = load(p)
        tot["rows"] += len(rows)
        tot["eps"] += (max([r.get("ep", 0) for r in rows]) + 1) if rows else 0
        for r in rows:
            nm = r.get("aname") or ""
            d = r.get("dmg") or 0.0
            if nm:
                a = acts[nm]
                a["n"] += 1
                if d > 0.005:
                    a["hit"] += 1
                a["dmg"] += d
                if r.get("dist") is not None:
                    a["dist"].append(r["dist"])
                dmg_sum += d
            if nm == "still":
                whys[r.get("why") or ""] += 1
            if r.get("pos_ok") is False:
                poswhy[r.get("pos_why") or "?"] += 1
            o42 = r.get("obs42")
            if isinstance(o42, list) and len(o42) >= 42:
                try:
                    airs[int(round(float(o42[41])))] += 1
                except Exception:
                    airs["bad"] += 1
    print("行数 %d  局数 %d  总伤害 %.4f" % (tot["rows"], tot["eps"], dmg_sum))
    print("still 归因:", dict(whys.most_common(8)))
    print("pos_ok False %d  原因 %s" % (sum(poswhy.values()), dict(poswhy)))
    print("air_lv:", dict(sorted(airs.items(), key=lambda kv: str(kv[0]))))
    print("\n%-10s %5s %5s %8s %7s %10s" % ("act", "n", "hit", "rate", "per", "dist_med"))
    order = sorted(acts.items(), key=lambda kv: -kv[1]["n"])
    for nm, a in order:
        if nm.startswith("move_"):
            continue
        ds = sorted(a["dist"])
        dmed = ds[len(ds)//2] if ds else float("nan")
        print("%-10s %5d %5d %8.2f %7.4f %10.2f"
              % (nm, a["n"], a["hit"], a["hit"]/max(1,a["n"]), a["dmg"]/max(1,a["n"]), dmed))
    mv = sum(a["n"] for nm, a in acts.items() if nm.startswith("move_"))
    st = acts.get("still", {"n": 0})["n"]
    print("\nmove %d  still %d  其它 %d" % (mv, st, tot["rows"] - mv - st))

if __name__ == "__main__":
    main(sys.argv[1:] or [r"..\.cap\teach-1108-1438*.jsonl"])
