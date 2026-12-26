# -*- coding: utf-8 -*-
"""\u5b9e\u6d4b\u300c\u6280\u80fd\u540e\u7acb\u5373\u8d70\u4f4d\u4f1a\u4e0d\u4f1a\u53d6\u6d88\u4f24\u5bb3\u300d\u2014\u2014\u76f4\u63a5\u9a8c\u8bc1 `_atk_hold` \u7684 5 \u62cd\u5230\u5e95\u6709\u6ca1\u6709\u5fc5\u8981\u3002

\u5f85\u6d4b\u5047\u8bbe\uff1a`act_once()` \u5728\u6280\u80fd\u540e\u5f3a\u5236 still 5 \u62cd\uff08\u5965\u4e49 16~20\uff09\uff0c
\u5360\u5168\u91cf still \u7684 46%\u3002\u5982\u679c dmg \u5728\u7b2c 0/1/2 \u62cd\u5c31\u843d\u5730\u5b8c\u6bd5\uff0c\u90a3 4 \u62cd\u5c31\u662f\u767d\u7b49\u3002

\u7528\u6cd5\uff1a
  py -u hold_probe.py --acts skill3,skill1,c2a --delays 0,1,2,3,5 --reps 3
"""
import argparse, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import autoplay as AP, hold_cal as HC, nrt_hold as H, nrt_actions as A

def walk_to(ex, tgt, tol=0.30, max_ticks=90):
    d = None
    for _ in range(max_ticks):
        st = ex.read()
        if st is None: return None
        d = st["dist"]
        if d is None:
            return None
        if abs(d - tgt) <= tol:
            ex.act.send("act1 8"); time.sleep(0.12); return d
        mv = ex.dir_toward(st["self"], st["opp"]) if d > tgt else ex.dir_away(st["self"], st["opp"])
        ex.act.send("act1 %d" % mv); time.sleep(0.10)
    ex.act.send("act1 8"); time.sleep(0.12)
    return d

def trial(ex, act, nm, delay, tgt=1.0):
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.9)
    d = walk_to(ex, tgt)
    if d is None: return None
    st = ex.read()
    mv = ex.dir_toward(st["self"], st["opp"]) if st else 8
    idx = AP.NAME_IDX[nm]
    if A.is_ult(idx):
        o = HC.refill(act)
        if o is None or o < A.min_orbs(idx):
            return None
    h0 = HC.hp_now()
    H.press(act, idx)
    # \u5ef6\u8fdf delay \u62cd\u540e\u5f00\u59cb\u5f80\u524d\u8d70\uff08\u6253\u65ad\u52a8\u753b\uff09
    for _ in range(delay):
        time.sleep(0.10)
    if delay >= 0:
        ex.act.send("act1 %d" % mv)
    lo, at, t0 = h0, None, time.time()
    while time.time() - t0 < 2.4:
        time.sleep(0.085)
        h = HC.hp_now()
        if h is None: continue
        if h < lo - 1e-5:
            lo = h
            if at is None: at = round(time.time()-t0, 2)
    ex.act.send("act1 8")
    return {"act": nm, "delay": delay, "d": round(float(d),3),
            "dmg": round(float(h0-lo),4), "hit": bool(h0-lo > HC.HIT_EPS), "at": at}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,skill1,c2a,c3c2,c3a,c1a,skill2")
    ap.add_argument("--delays", default="0,1,2,3,5")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()
    AP.yield_panel(2400)
    import nrtnet
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    rows = []
    for nm in a.acts.split(","):
        for delay in [int(x) for x in a.delays.split(",")]:
            for _ in range(a.reps):
                r = trial(ex, act, nm, delay)
                if r:
                    rows.append(r)
                    print("  %-7s delay=%d d=%.3f dmg=%.4f hit=%s at=%s"
                          % (r["act"], r["delay"], r["d"], r["dmg"], r["hit"], r["at"]))
    print("=== \u6c47\u603b\uff08\u540c\u4e00\u62db\uff0c\u5ef6\u8fdf\u8d8a\u5927\u4f24\u5bb3\u8d8a\u4f4e = \u8d70\u4f4d\u771f\u7684\u4f1a\u53d6\u6d88\uff09===")
    import collections
    g = collections.defaultdict(list)
    for r in rows: g[(r["act"], r["delay"])].append(r["dmg"])
    for k in sorted(g):
        v = g[k]
        print("  %-7s delay=%d  n=%d  \u5747\u4f24 %.4f  \u547d\u4e2d %d/%d"
              % (k[0], k[1], len(v), sum(v)/len(v), sum(1 for x in v if x > HC.HIT_EPS), len(v)))
    out = os.path.join(HERE, "..", "models", "hold_probe.json")
    json.dump({"rows": rows, "t": time.time()}, open(out,"w",encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)
    AP.resume_panel()

if __name__ == "__main__":
    main()
