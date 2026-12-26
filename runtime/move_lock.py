# -*- coding: utf-8 -*-
"""\u5173\u952e\u5b9e\u9a8c\uff1a\u6280\u80fd\u524d\u6447 / \u540e\u6447\u671f\u95f4\u6447\u6746\u5230\u5e95\u80fd\u4e0d\u80fd\u771f\u7684\u63a8\u52a8\u89d2\u8272\uff1f

`autoplay.act_once()` \u5728\u6280\u80fd\u540e\u5f3a\u5236 still 5 \u62cd\uff08\u5965\u4e49 16~20\uff09\uff0c\u7406\u7531\u5199\u7684\u662f
\u300c\u524d\u6447/\u6536\u62db\u671f\u95f4\u4e0d\u8bb8\u8d70\u4f4d\u300d\u3002\u4f46 hold_probe.py \u5df2\u7ecf\u8bc1\u660e\uff1a\u6280\u80fd\u540e
0.3s / 0.8s \u624d\u5f00\u59cb\u8d70\u4f4d\uff0c\u4f24\u5bb3\u4e00\u5206\u4e0d\u5c11\u3002\u6240\u4ee5\u90a3 5 \u62cd\u5230\u5e95\u5728\u9632\u4ec0\u4e48\uff1f
\u53ea\u53ef\u80fd\u662f\u300c\u9632\u6b62\u6280\u80fd\u52a8\u753b\u88ab\u6253\u65ad\u300d\u2014\u2014\u90a3\u5c31\u8981\u5148\u77e5\u9053\u6280\u80fd\u671f\u95f4\u6447\u6746\u5230\u5e95\u80fd\u4e0d\u80fd\u4ea7\u751f\u4f4d\u79fb\u3002

\u5ea6\u91cf\uff1a\u6280\u80fd\u524d x0 -> \u6280\u80fd\u540e\u7acb\u5373\u6309\u65b9\u5411 d \u8fde\u7eed 4 \u62cd -> x1\u3002
  \u4f4d\u79fb\u91cf\u63a5\u8fd1 0  = \u6447\u6746\u88ab\u9501\uff08\u90a3 still \u672c\u6765\u5c31\u662f no-op\uff0c\u4e0d\u4e8f\uff09
  \u4f4d\u79fb\u91cf\u6b63\u5e38   = \u6447\u6746\u672a\u9501\uff08\u90a3 still \u662f\u767d\u767d\u4e22\u6389\u7684\u673a\u4f1a\uff09
"""
import argparse, json, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import autoplay as AP, hold_cal as HC, nrt_hold as H, pos_live as PL

def walk_to(ex, tgt, tol=0.30, max_ticks=90):
    d = None
    for _ in range(max_ticks):
        st = ex.read()
        if st is None: return None
        d = st["dist"]
        if d is None: return None
        if abs(d - tgt) <= tol:
            ex.act.send("act1 8"); time.sleep(0.12); return d
        mv = ex.dir_toward(st["self"], st["opp"]) if d > tgt else ex.dir_away(st["self"], st["opp"])
        ex.act.send("act1 %d" % mv); time.sleep(0.10)
    ex.act.send("act1 8"); time.sleep(0.12)
    return d

def dist3(a, b):
    return math.sqrt((a[0]-b[0])**2 + ((a[1]+a[2])-(b[1]+b[2]))**2/2.0)

def one(ex, act, nm, tgt=1.0, move_ticks=4):
    AP.prepare(act, reset=True, summon=True); time.sleep(0.9)
    if walk_to(ex, tgt) is None: return None
    st = ex.read()
    if st is None: return None
    mv = ex.dir_toward(st["self"], st["opp"])
    x0 = st["self"]
    H.press(act, AP.NAME_IDX[nm])
    # \u6280\u80fd\u540e\u7acb\u5373\u8fde\u7eed\u540c\u65b9\u5411 N \u62cd\uff08\u4e0d\u53d1 still\uff09
    for _ in range(move_ticks):
        act.send("act1 %d" % mv); time.sleep(0.10)
    time.sleep(0.10)
    x1 = (PL.read() or {}).get("self")
    act.send("act1 8"); time.sleep(0.10)
    return {"act": nm, "x0": x0, "x1": x1,
            "mv": (round(dist3(x0, x1), 3) if x1 else None), "dir": mv}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,skill1,ult_a,attack")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()
    AP.yield_panel(2400)
    import nrtnet
    act = nrtnet.ActClient(); ex = AP.Expert(act)
    rows = []
    for nm in a.acts.split(","):
        for _ in range(a.reps):
            r = one(ex, act, nm)
            if r:
                rows.append(r)
                print("  %-7s dir=%d  x0=%s -> \u4f4d\u79fb %s" % (r["act"], r["dir"], r["x0"], r["mv"]))
    print("=== \u6c47\u603b ===")
    import collections
    g = collections.defaultdict(list)
    for r in rows:
        if r["mv"] is not None: g[r["act"]].append(r["mv"])
    for k, v in g.items():
        print("  %-7s n=%d  \u5e73\u5747\u4f4d\u79fb %.3f  \u6700\u5927 %.3f" % (k, len(v), sum(v)/len(v), max(v)))
    out = os.path.join(HERE, "..", "models", "move_lock.json")
    json.dump({"rows": rows, "t": time.time()}, open(out,"w",encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)
    AP.resume_panel()

if __name__ == "__main__":
    main()
