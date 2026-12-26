# -*- coding: utf-8 -*-
"""★ 测通灵(15)/密卷(16) 的真实 CD：**关无尽火力**。

手法：复位 → 召唤 → 面向 → 抬杆 → 按一次（记为 t=0）→ 之后每 1.5 s 再按一次，
记录每次是否掉血。第一次掉血的时刻 = CD 已好。跑 60 s。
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
# ★ 关掉无尽火力，CD 才会真的走
P.set_switch(P.SW_INF_FIRE, False)
P.set_switch(P.SW_ENEMY_ATK, False)
P.set_switch(P.SW_NO_REGEN, True)
print("INF_FIRE now", P.is_on(P.SW_INF_FIRE))

def cd_probe(idx, name, span=60.0, step=1.5):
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
    print("\n=== %s (act1 %d) ===" % (name, idx))
    t0 = time.time()
    last = None
    hits = []
    while time.time() - t0 < span:
        # 每轮先重新召唤+面向（防止被推远/转向），但**不复位**
        P.summon_enemy()
        LC.settle(timeout=1.5, need=0.3)
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if me and them:
            d, dot = LC.dir_facing(me, them)
            LC.face(act, d)
        LC.release(act); time.sleep(0.12)
        h0 = HT.read_pair(); v0 = h0[1] if h0 else None
        H.press(act, idx)
        time.sleep(1.1)
        LC.settle(timeout=1.2, need=0.3)
        h1 = HT.read_pair(); v1 = h1[1] if h1 else None
        dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
        t = round(time.time() - t0, 1)
        ok = dmg > 0.0015
        print("  t=%5.1f dmg=%.4f %s" % (t, dmg, "HIT" if ok else "-"))
        if ok:
            hits.append(t)
        time.sleep(max(0.0, step - 1.1))
    # 第一次 HIT 之后的下一次 HIT 间隔 = CD
    gaps = [round(hits[i+1]-hits[i], 1) for i in range(len(hits)-1)]
    print("  hits at", hits, "gaps", gaps)
    return hits, gaps

h1, g1 = cd_probe(15, "summon")
h2, g2 = cd_probe(16, "scroll")
H.release_stick(act, 0.5)
P.set_switch(P.SW_INF_FIRE, True)
print("\nsummon hits", h1, "gaps", g1)
print("scroll hits", h2, "gaps", g2)
