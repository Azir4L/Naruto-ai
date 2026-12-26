# -*- coding: utf-8 -*-
"""_rg3.py —— 贴墙 vs 中场：同一个方向键在不同 x 位置的位移"""
import math, time
import nrtread as NR, pos_live as PM, nrtnet, relaunch as R, arena as A
NR.reset_reader(); PM.reload()
act = nrtnet.ActClient()

def selfpos():
    return (PM.read() or {}).get("self")

def hold(d, secs=0.5):
    act.send("act1 8"); time.sleep(0.45)
    a = selfpos()
    t0 = time.time()
    while time.time()-t0 < secs: act.send("act1 %d" % d); time.sleep(0.03)
    act.send("act1 8"); time.sleep(0.45)
    b = selfpos()
    if not a or not b: return None, None, None
    du = b[0]-a[0]; dv = ((b[1]+b[2])-(a[1]+a[2]))/math.sqrt(2)
    return a, du, dv

def goto(d, target_x, tries=20):
    for _ in range(tries):
        p = selfpos()
        if not p: return None
        if abs(p[0]-target_x) < 0.8: return p
        s = 2 if p[0] < target_x else 6
        hold(s, 0.35)
    return selfpos()

print("=== 起点归位 ===")
p = goto(2, 0.0)
print("now", None if not p else [round(v,2) for v in p])

for x_tgt in [0.0, 3.0, 5.5, 6.8, 7.4]:
    p = goto(2, x_tgt)
    if not p: print("  goto fail"); continue
    print("\n--- 目标 x=%.1f  实际 x=%+.3f ---" % (x_tgt, p[0]))
    for d, lbl in [(2, "朝右(+x)"), (6, "朝左(-x)")]:
        a, du, dv = hold(d, 0.5)
        if a is None: print("   %s READ FAIL" % lbl); continue
        print("   %-10s from x=%+.3f  du=%+.3f dv=%+.3f" % (lbl, a[0], du, dv))
act.send("act1 8"); act.close()
