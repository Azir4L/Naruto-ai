# -*- coding: utf-8 -*-
"""_rg1.py —— 抬杆后重按的最小安全空档（每档 6 次，交替方向避免贴墙）"""
import math, time
import nrtread as NR, pos_live as PM, nrtnet, relaunch as R
NR.reset_reader(); PM.reload()
act = nrtnet.ActClient()
def selfpos():
    return (PM.read() or {}).get("self")
def du(a, b):
    return abs(b[0]-a[0])
# 先回中场：连续朝 2 走，边测边看
R.tap(1024, 88); time.sleep(1.5)
for _ in range(12):
    p = selfpos()
    if not p or abs(p[0]) < 2.0: break
    d = 2 if p[0] < 0 else 6
    act.send("act1 8"); time.sleep(0.6)
    t0 = time.time()
    while time.time()-t0 < 0.45: act.send("act1 %d" % d); time.sleep(0.03)
    act.send("act1 8"); time.sleep(0.6)
p = selfpos(); print("start", None if not p else [round(v,3) for v in p])

for gap in [0.00, 0.10, 0.20, 0.30, 0.40, 0.50, 0.70]:
    ok = 0; vals = []
    for k in range(6):
        d = 2 if k % 2 == 0 else 6
        act.send("act1 8"); time.sleep(gap)
        a = selfpos()
        t0 = time.time()
        while time.time()-t0 < 0.40: act.send("act1 %d" % d); time.sleep(0.03)
        act.send("act1 8"); time.sleep(0.35)
        b = selfpos()
        if not a or not b: continue
        v = du(a, b)
        vals.append(round(v,2))
        if v >= 0.30: ok += 1
    print("gap %.2f  ok %d/6  %s" % (gap, ok, vals))
act.send("act1 8"); act.close()
