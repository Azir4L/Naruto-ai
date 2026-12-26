# -*- coding: utf-8 -*-
"""_rg8.py —— 连续发 N 次 act1 8（对已松开的摇杆重复 finger_up）之后再推杆，能否走"""
import math, time
import nrtread as NR, pos_live as PM, nrtnet, relaunch as R
NR.reset_reader(); PM.reload()
act = nrtnet.ActClient()
def sp():
    return (PM.read() or {}).get("self")
def du(a, b):
    return abs(b[0]-a[0])

def trial(n8, d, hold=0.45):
    # 先归位到中场
    for _ in range(20):
        p = sp()
        if not p: return None
        if -4.0 < p[0] < 4.0: break
        s = 2 if p[0] < 0 else 6
        act.send("act1 %d" % s); time.sleep(0.25)
    act.send("act1 8"); time.sleep(0.45)
    for _ in range(n8):
        act.send("act1 8"); time.sleep(0.10)     # 复刻采集：每拍一次
    a = sp()
    if not a: return None
    t0 = time.time()
    while time.time()-t0 < hold:
        act.send("act1 %d" % d); time.sleep(0.03)
    act.send("act1 8"); time.sleep(0.35)
    b = sp()
    if not b: return None
    return round(du(a, b), 3)

print("%-8s %-10s %s" % ("N×act1 8", "方向", "位移"))
for n8 in [1, 3, 6, 12, 22, 40]:
    vals = []
    for k in range(3):
        d = 2 if k % 2 == 0 else 6
        v = trial(n8, d)
        vals.append(v)
    print("%-8d %-10s %s" % (n8, "2/6交替", vals))
act.send("act1 8"); act.close()
