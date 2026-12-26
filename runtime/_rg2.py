# -*- coding: utf-8 -*-
"""_rg2.py —— 在真实 autoplay 循环里记录每条协议消息 + 每拍坐标"""
import time, math, json
import nrtread as NR, pos_live as PM, nrtnet, nrt_hold as H, relaunch as R
NR.reset_reader(); PM.reload()

LOG = []
_orig_send = nrtnet.ActClient.send
def send2(self, cmd):
    LOG.append((round(time.time()-T0, 3), cmd))
    return _orig_send(self, cmd)
nrtnet.ActClient.send = send2

import autoplay as AP
T0 = time.time()
R.tap(1024, 88); time.sleep(1.5)

act = nrtnet.ActClient()
ex = AP.Expert(act, inject=False)
ex.target_dist = 1.2

rows = []
for t in range(60):
    st = ex.read()
    if not st:
        continue
    p0 = st.get("self")
    LOG.append((round(time.time()-T0,3), "--- beat %d start" % t))
    idx, nm = ex.act_once(st, time.time())
    H.press(act, idx)
    time.sleep(0.10)
    st2 = ex.read() or st
    p1 = st2.get("self")
    dd = None
    if p0 and p1:
        dd = math.sqrt(sum((p1[i]-p0[i])**2 for i in range(3)))
    rows.append((t, idx, nm, None if dd is None else round(dd,3), p0, p1))
    print("beat %-3d idx=%-2d %-8s moved=%s  self=%s" %
          (t, idx, nm, "None" if dd is None else "%.3f" % dd,
           None if not p1 else [round(v,2) for v in p1]))
act.send("act1 8"); act.close()

print("\n=== 协议序列 ===")
for dt, c in LOG[-80:]:
    print("%8.3f %s" % (dt, c))
