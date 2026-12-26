# -*- coding: utf-8 -*-
"""_rg9.py —— 采集循环里，move 拍的坐标序列（每 20ms 采一次），看游戏是否只是「延迟响应」"""
import math, time
import nrtread as NR, pos_live as PM, nrtnet, nrt_hold as H, relaunch as R
NR.reset_reader(); PM.reload()
import autoplay as AP

R.tap(1024, 88); time.sleep(1.5)
act = nrtnet.ActClient()
ex = AP.Expert(act, inject=False)
ex.target_dist = 1.2

# 只跑决策，不下发；专门找 move 拍自己下发，然后密集采样
n_moves = 0
for t in range(80):
    st = ex.read()
    if not st: continue
    idx, nm = ex.act_once(st, time.time())
    if not nm.startswith("move_"):
        H.press(act, idx)
        time.sleep(0.10)
        continue
    n_moves += 1
    d = idx
    act.send("act1 %d" % d)          # 采集器就是这样：只发一次 act1 <d>
    p0 = (PM.read() or {}).get("self")
    xs = []
    for k in range(10):
        time.sleep(0.02)
        p = (PM.read() or {}).get("self")
        xs.append(None if not p else round(p[0], 2))
    if n_moves <= 12:
        print("beat %-3d move_%d  x: %s" % (t, d, xs))
    if n_moves >= 12: break
act.send("act1 8"); act.close()
