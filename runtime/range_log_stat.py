# -*- coding: utf-8 -*-
"""range_log_stat.py —— 从采集日志统计每个槽位的「可靠射程上限」。

与 `range_from_log.py` 的区别：
- 后者用「命中率 >= 0.8 的最远桶」当 reliable，要求太严 —— 实战里没有
  任何技能能在多个距离上稳定 80%（对手在动、保护机制、连招打断）。
- 这里改用**半峰判据**：先找该技能命中率最高的距离档（峰值），再把
  「命中率 >= 峰值一半」的最远距离当可靠上限。这样即使整体命中率只有
  30%，只要近处能到 60%，边界仍然判得出来。

只有样本数 >= MIN_N 的距离桶才参与计算，避免 3 个样本的运气桶主导结论。

    py range_log_stat.py                     # 打印表
    py range_log_stat.py --merge             # 写进 models/range_cal.json
    py range_log_stat.py --glob "teach-1104-*main1*" --min-n 8
"""
import argparse
import glob
import json
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
CAL = os.path.join(HERE, "..", "models", "range_cal.json")
OUT = os.path.join(HERE, "..", "models", "range_log_stat.json")

BUCKET = 0.30
HIT_EPS = 0.0015


def load(pattern="teach-*.jsonl"):
    rows = []
    files = sorted(glob.glob(os.path.join(CAP, pattern)))
    for p in files:
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            a = r.get("aname") or ""
            if not a or a.startswith("move_") or a == "still" or r.get("tail"):
                continue
            loc = r.get("loc") or {}
            if loc.get("dist") is None:
                continue
            dmg = float(r.get("dmg") or 0.0)
            rows.append({"act": a, "d": float(loc["dist"]),
                         "hit": dmg > HIT_EPS, "dmg": dmg})
    return rows, [os.path.basename(p) for p in files]


def bucket(d):
    return round(round(d / BUCKET) * BUCKET, 2)


def analyse(rows, min_n=8, half=0.5):
    by = defaultdict(list)
    for r in rows:
        by[(r["act"], bucket(r["d"]))].append(r)
    acts = sorted({k[0] for k in by})
    out = {}
    for a in acts:
        keys = sorted(k[1] for k in by if k[0] == a)
        curve = []
        for d in keys:
            rs = by[(a, d)]
            if len(rs) < min_n:
                continue
            hits = sum(1 for x in rs if x["hit"])
            curve.append({"d": d, "n": len(rs), "hits": hits,
                          "rate": round(hits / float(len(rs)), 3),
                          "dmg": round(sum(x["dmg"] for x in rs) / len(rs), 4)})
        if not curve:
            out[a] = {"n": sum(len(by[(a, d)]) for d in keys), "curve": [],
                      "reliable": None, "peak": None, "edge": None, "dead": None}
            continue
        peak = max(c["rate"] for c in curve)
        above = [c["d"] for c in curve if c["rate"] >= half * peak]
        below = [c for c in curve if c["rate"] < 0.2]
        out[a] = {
            "n": sum(c["n"] for c in curve),
            "hits": sum(c["hits"] for c in curve),
            "peak": round(peak, 3),
            "reliable": max(above) if above else None,
            "edge": above[-1] if above else None,
            "dead": min(c["d"] for c in below) if below else None,
            "curve": curve,
        }
    return out


def show(res):
    print("%-8s %6s %5s %6s %8s %6s" %
          ("act", "n", "hits", "peak", "reliable", "dead"))
    for a, v in sorted(res.items(), key=lambda kv: -kv[1]["n"]):
        print("%-8s %6d %5s %5.0f%% %8s %6s"
              % (a, v["n"], v.get("hits", 0), 100 * (v.get("peak") or 0),
                 v["reliable"], v["dead"]))
    print()
    for a, v in sorted(res.items(), key=lambda kv: -kv[1]["n"]):
        if not v["curve"]:
            continue
        print("%-8s %s" % (a, " ".join("%.1f:%2.0f%%(n%d)"
                                       % (c["d"], c["rate"] * 100, c["n"])
                                       for c in v["curve"])))


def merge(res, path=CAL):
    cal = {}
    if os.path.exists(path):
        cal = json.load(open(path, encoding="utf-8"))
    skills = cal.setdefault("skills", {})
    changed = []
    for a, v in res.items():
        if v["reliable"] is None:
            continue
        s = skills.setdefault(a, {})
        st = s.setdefault("_stat", {})
        st["reliable"] = v["reliable"]
        st["peak"] = v["peak"]
        st["n"] = v["n"]
        st["src"] = "log-halfpeak"
        changed.append((a, s.get("max_hit"), v["reliable"]))
    json.dump(cal, open(path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="teach-*.jsonl")
    ap.add_argument("--min-n", type=int, default=8)
    ap.add_argument("--half", type=float, default=0.5)
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    rows, files = load(args.glob)
    if not args.quiet:
        print("[log] %d 文件，攻击样本 %d" % (len(files), len(rows)))
    if len(rows) < 50:
        print("[log] 样本太少（%d），不予统计。" % len(rows))
        return 1
    res = analyse(rows, min_n=args.min_n, half=args.half)
    show(res)
    json.dump({"files": files, "min_n": args.min_n, "half": args.half, "res": res},
              open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("\n-> " + OUT)
    if args.merge:
        ch = merge(res)
        print("\n[merge] 已写入 range_cal.json:")
        for a, old, new in ch:
            print("  %-8s max_hit %s -> reliable %s" % (a, old, new))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
