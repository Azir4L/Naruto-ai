# -*- coding: utf-8 -*-
"""摇杆可靠性：连续 move 与 「松-按」交替，谁的成功率高？"""
import sys, time
sys.path.insert(0, ".")
import nrtnet, pos_live as PL
c = nrtnet.ActClient()
def uvp():
    r = PL.read() or {}
    p = r.get("self")
    return None if not p else (p[0], (p[1]+p[2])/1.4142135623730951)
def trial(d, cycle, hold=0.22):
    c.send("act1 8"); time.sleep(0.35)
    a = uvp()
    if not a: return None
    t0=time.time(); n=0
    while time.time()-t0 < hold:
        if cycle:
            c.send("act1 8"); time.sleep(0.02)
            c.send("move %d" % d)
        else:
            c.send("move %d" % d)
        n+=1
        time.sleep(0.03)
    c.send("act1 8"); time.sleep(0.15)
    b = uvp()
    if not b: return None
    du, dv = b[0]-a[0], b[1]-a[1]
    return abs(du)+abs(dv)
print("=== 连续 move（不松）===")
ok=0; tot=0
for i in range(12):
    d = 2 if i%2==0 else 6
    m = trial(d, cycle=False)
    tot+=1; ok += (1 if (m or 0) >= 0.15 else 0)
    print("  #%2d d=%d move=%.3f %s" % (i, d, m or 0, "OK" if (m or 0)>=0.15 else "MISS"))
print("  -> %d/%d" % (ok, tot))
print("=== 松-按交替 ===")
ok2=0; tot2=0
for i in range(12):
    d = 2 if i%2==0 else 6
    m = trial(d, cycle=True)
    tot2+=1; ok2 += (1 if (m or 0) >= 0.15 else 0)
    print("  #%2d d=%d move=%.3f %s" % (i, d, m or 0, "OK" if (m or 0)>=0.15 else "MISS"))
print("  -> %d/%d" % (ok2, tot2))
c.close()
