# -*- coding: utf-8 -*-
"""不松杆的「唤醒」手法：先推一个相邻方向再切回来，能否让首次丢失的按下生效？"""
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
def wake(d, secs=0.30):
    """推 d；若 0.12s 内没动，用相邻方向抖一下再切回 d。不动杆。"""
    a = uvp()
    hold(d, 0.14)
    b = uvp()
    if abs(b[0]-a[0]) + abs(b[1]-a[1]) >= 0.10:
        return True, "direct"
    alt = (d + 2) % 8
    hold(alt, 0.10)
    hold(d, 0.14)
    cc = uvp()
    if abs(cc[0]-a[0]) + abs(cc[1]-a[1]) >= 0.10:
        return True, "woke"
    return False, "dead"
ok=0
for i in range(12):
    c.send("act1 8"); time.sleep(0.30)
    d = [2,6,0,4][i%4]
    good, how = wake(d)
    ok += good
    print("  #%2d d=%d %-6s %s" % (i, d, how, "OK" if good else "DEAD"))
print("  -> %d/12 唤醒成功" % ok)
c.send("act1 8"); c.close()
