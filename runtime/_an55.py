# -*- coding: utf-8 -*-
"""lockfix vs tfpos2 对照（修字段名：坐标在 loc.self / loc.opp / loc.dist）。"""
import glob
import json
import os
import sys

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
TIGHT = 0.05


def rows(pat):
    out = []
    for fp in sorted(glob.glob(os.path.join(CAP, pat))):
        for line in open(fp, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict):
                out.append(o)
    return out


def q(d, p):
    if not d:
        return float("nan")
    return d[min(len(d) - 1, int(len(d) * p))]


def stat(name, rs):
    n = len(rs)
    if not n:
        print("=== %s: 空 ===" % name)
        return
    locs = []
    for r in rs:
        l = r.get("loc")
        locs.append(l if isinstance(l, dict) else {})
    xs = [l["self"][0] for l in locs if l.get("self")]
    ds = [l["dist"] for l in locs if l.get("dist") is not None]
    wall = sum(1 for v in xs if abs(v) > 7.0)
    tight = sum(1 for v in ds if v < TIGHT)
    ds_s = sorted(ds)
    why = {}
    acts = {}
    for r in rs:
        w = r.get("why") or ""
        why[w] = why.get(w, 0) + 1
        a = r.get("aname") or ""
        acts[a] = acts.get(a, 0) + 1
    pos_bad = sum(1 for r in rs if r.get("pos_ok") is False)
    dmg = sum(float(r.get("dmg") or 0.0) for r in rs)
    hits = sum(1 for r in rs if r.get("hit"))
    print("=== %s  n=%d ===" % (name, n))
    print("  贴墙 |x|>7.0: %d (%.1f%%)   贴脸 dist<%.2f: %d (%.1f%%)"
          % (wall, 100.0 * wall / max(1, len(xs)), TIGHT,
             tight, 100.0 * tight / max(1, len(ds))))
    print("  dist p10=%.3f p50=%.3f p90=%.3f max=%.3f"
          % (q(ds_s, 0.1), q(ds_s, 0.5), q(ds_s, 0.9), ds_s[-1] if ds_s else -1))
    print("  pos_ok False %d   dmg 合计 %.4f   hit %d   每步伤害 %.6f"
          % (pos_bad, dmg, hits, dmg / n))
    print("  why: %s" % sorted(why.items(), key=lambda kv: -kv[1])[:8])
    print("  acts: %s" % sorted(acts.items(), key=lambda kv: -kv[1])[:10])
    # 贴墙段长度
    runs, cur = [], 0
    for v in xs:
        if abs(v) > 7.0:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    if runs:
        runs.sort()
        print("  贴墙连续段 n=%d p50=%d max=%d" % (len(runs), runs[len(runs) // 2], runs[-1]))


def main():
    a = sys.argv[1] if len(sys.argv) > 1 else "lockfix"
    stat(a, rows("*%s*.jsonl" % a))
    stat("tfpos2", rows("*tfpos2*.jsonl"))
    stat("gap50", rows("*gap50*.jsonl"))


if __name__ == "__main__":
    main()
