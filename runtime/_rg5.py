# -*- coding: utf-8 -*-
"""_rg5.py —— 判定「连续推同向」是否会永久失效（这是采集器的常态）"""
import math, time
import nrtread as NR, pos_live as PM, nrtnet, relaunch as R
NR.reset_reader(); PM.reload()
act = nrtnet.ActClient()
def sp():
    return (PM.read() or {}).get("self")

print("start", [round(v,2) for v in (sp() or [0,0,0])])

def burst(d, n=12, gap=0.03):
    """连续推 n 拍，返回每拍后的 x（看什么时候停）"""
    xs = []
    for k in range(n):
        act.send("act1 %d" % d)
        time.sleep(gap)
        p = sp()
        if p: xs.append(round(p[0], 2))
        else: xs.append(None)
    return xs

# A: 从当前位置连续推 6（-x），不限时
print("\nA: 连续 act1 6 ×20（无松杆，每拍 30ms）")
xs = burst(6, 20)
print("   x 序列", xs)
print("\nB: 松杆 0.5s 后再连续推 6 ×20")
act.send("act1 8"); time.sleep(0.5)
xs = burst(6, 20)
print("   x 序列", xs)
print("\nC: 松杆 0.5s 后连续推 2 ×20")
act.send("act1 8"); time.sleep(0.5)
xs = burst(2, 20)
print("   x 序列", xs)
act.send("act1 8"); act.close()
