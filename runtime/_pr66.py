# -*- coding: utf-8 -*-
"""★ 测 summon(通灵) / scroll(密卷) 的伤害**落地时间曲线**。

原因：sum2 里 summon 15 次 hit 12（率 0.80 正常），但 per 只有 0.0227，
而受控单发实测是 0.0951 —— 差 4 倍，说明伤害落在归因窗口（LAG_MAX=24 拍
= 2.4 s）之外，或者被拆成很多笔小于 HIT_EPS 的碎块。

手法：20 Hz 轮询血量 4 s，打印每次掉血的时刻与金额。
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

act = ActClient()
P.set_switch(P.SW_INF_FIRE, True)
P.set_switch(P.SW_ENEMY_ATK, False)
P.set_switch(P.SW_NO_REGEN, True)

def curve(idx, name, reps=4, span=4.0):
    print("\n=== %s (act1 %d) 伤害时间曲线 ===" % (name, idx))
    for k in range(reps):
        R.tap(*P.HUD_RESET, wait=2.2)
        LC.recenter(act)
        P.summon_enemy()
        LC.settle(timeout=3.0, need=0.4)
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if me and them:
            d, dot = LC.dir_facing(me, them)
            LC.face(act, d)
        LC.release(act); time.sleep(0.15)
        base = HT.read_pair()
        v0 = base[1] if base else None
        t0 = time.time()
        H.press(act, idx)
        prev = v0
        events = []
        while time.time() - t0 < span:
            time.sleep(0.05)
            r = HT.read_pair()
            v = r[1] if r else None
            if v is None or prev is None:
                prev = v; continue
            if v < prev - 1e-6:
                events.append((round(time.time()-t0, 2), round(prev-v, 4)))
            prev = v
        tot = sum(x[1] for x in events)
        print("  #%d events=%s  total=%.4f" % (k, events, tot))

curve(15, "summon")
curve(16, "scroll")
H.release_stick(act, 0.5)
