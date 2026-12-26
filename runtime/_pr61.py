# -*- coding: utf-8 -*-
"""★ 通灵(15) / 密卷(16) 的射程扫描。

目的：`models/range_cal.json` 里这两个是 `scroll 1.20 / summon 3.00`（手写估值），
但刚才的受控测试里 summon 在 dist 2.3、scroll 在 1.712 都能稳定命中 —— 说明 1.20 偏小。

手法：用 `LC.walk_to(act, tgt)` 把距离摆到各档，再抬杆、面向、按一次，看掉血。
每档 4 次（不同方向/站位）。
"""
import os, sys, time
sys.path.insert(0, os.getcwd())
import relaunch as R
import panel as P
import htable as HT
import pos_live as PL
import lp_cal as LC
import nrt_hold as H
from nrtnet import ActClient

print("pid", R.pid())
act = ActClient()
P.set_switch(P.SW_INF_FIRE, True)
P.set_switch(P.SW_ENEMY_ATK, False)
P.set_switch(P.SW_NO_REGEN, True)

TARGETS = [0.6, 1.0, 1.4, 1.8, 2.2, 2.6, 3.2]

def sweep(idx, name, reps=4):
    print("\n=== %s (act1 %d) ===" % (name, idx))
    res = {}
    for tgt in TARGETS:
        hits = 0; tot = 0.0; got = []
        for k in range(reps):
            R.tap(*P.HUD_RESET, wait=2.0)
            LC.recenter(act)
            P.summon_enemy()
            LC.settle(timeout=3.0, need=0.4)
            try:
                LC.walk_to(act, tgt, tol=0.20, max_ticks=40)
            except Exception:
                pass
            st = PL.read() or {}
            me, them = st.get("self"), st.get("opp")
            if me and them:
                d, dot = LC.dir_facing(me, them)
                LC.face(act, d)
            LC.release(act)
            time.sleep(0.15)
            real = (PL.read() or {}).get("dist")
            h0 = HT.read_pair()
            v0 = h0[1] if h0 else None
            H.press(act, idx)
            time.sleep(1.6)
            LC.settle(timeout=2.5, need=0.4)
            h1 = HT.read_pair()
            v1 = h1[1] if h1 else None
            dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
            if dmg > 0.0015:
                hits += 1
            tot += dmg
            got.append((round(real or -1, 3), round(dmg, 4)))
        rate = hits / float(reps)
        res[tgt] = (hits, reps, rate, tot, got)
        print("  tgt %.1f -> hit %d/%d rate %.2f dmg %.4f  %s"
              % (tgt, hits, reps, rate, tot, got))
    return res

r1 = sweep(15, "summon")
r2 = sweep(16, "scroll")
H.release_stick(act, 0.5)
print("\n=== 汇总 ===")
for tgt in TARGETS:
    print("  tgt %.1f  summon %.2f (%.4f)   scroll %.2f (%.4f)"
          % (tgt, r1[tgt][2], r1[tgt][3], r2[tgt][2], r2[tgt][3]))
