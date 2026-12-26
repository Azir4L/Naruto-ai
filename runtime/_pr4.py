# -*- coding: utf-8 -*-
"""方向切换：不松杆直接改方向，切得动吗？"""
import sys, time
sys.path.insert(0, ".")
import nrtnet, pos_live as PL
c = nrtnet.ActClient()
def uvp():
    r = PL.read() or {}
    p = r.get("self")
    return None if not p else (p[0], (p[1]+p[2])/1.4142135623730951)
def hold(d, secs):
    t0=time.time()
    while time.time()-t0 < secs:
        c.send("move %d" % d); time.sleep(0.03)
def seg(label, a, b):
    print("  %-22s du=%+.3f dv=%+.3f  (|d|=%.3f)" % (label, b[0]-a[0], b[1]-a[1], abs(b[0]-a[0])+abs(b[1]-a[1])))
for trial in range(3):
    c.send("act1 8"); time.sleep(0.4)
    a = uvp(); hold(2, 0.45); b = uvp(); seg("move2 (E) 0.45s", a, b)
    hold(0, 0.45); d = uvp(); seg("-> move0 (N) 0.45s", b, d)
    hold(4, 0.45); e = uvp(); seg("-> move4 (S) 0.45s", d, e)
    hold(6, 0.45); f = uvp(); seg("-> move6 (W) 0.45s", e, f)
    print()
c.send("act1 8")
c.close()
