# -*- coding: utf-8 -*-
"""★ 通灵(15)/密卷(16) 的远距离射程 + 无尽火力下的 CD。

A) 远距射程：tgt 4.0 / 5.0 / 6.0 / 7.0，每档 4 次。
B) 无尽火力下的实际可用间隔：连按 12 次（不复位、不召唤），记录每次是否 HIT。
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
P.set_switch(P.SW_INF_FIRE, False)
P.set_switch(P.SW_ENEMY_ATK, False)
P.set_switch(P.SW_NO_REGEN, True)

FAR = [4.0, 5.0, 6.0, 7.0]

def far(idx, name, reps=4):
    print("\n=== %s far range ===" % name)
    for tgt in FAR:
        got = []
        for k in range(reps):
            R.tap(*P.HUD_RESET, wait=2.0)
            LC.recenter(act)
            P.summon_enemy()
            LC.settle(timeout=3.0, need=0.4)
            # 先往反方向走远
            try:
                s, r = LC.here()
                if s and r.get("opp"):
                    d, dot = LC.dir_facing(s, r["opp"])
                    away = (d + 4) % 8
                    t0 = time.time()
                    while time.time() - t0 < 3.2:
                        act.send("move %d" % away)
                        time.sleep(0.03)
                        st = PL.read() or {}
                        if (st.get("dist") or 0) >= tgt:
                            break
                    LC.release(act)
            except Exception:
                pass
            st = PL.read() or {}
            me, them = st.get("self"), st.get("opp")
            if me and them:
                d2, dot = LC.dir_facing(me, them)
                LC.face(act, d2)
            LC.release(act); time.sleep(0.15)
            real = (PL.read() or {}).get("dist")
            h0 = HT.read_pair(); v0 = h0[1] if h0 else None
            H.press(act, idx)
            time.sleep(1.8)
            LC.settle(timeout=2.5, need=0.4)
            h1 = HT.read_pair(); v1 = h1[1] if h1 else None
            dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
            got.append((round(real or -1, 2), round(dmg, 4)))
        hits = sum(1 for _d, x in got if x > 0.0015)
        print("  far %.1f -> %d/%d  %s" % (tgt, hits, reps, got))

far(15, "summon")
far(16, "scroll")

# B) 无尽火力下的可用间隔
P.set_switch(P.SW_INF_FIRE, True)
print("\n=== INF_FIRE 连按（不复位不召唤）===")
for idx, name in ((15, "summon"), (16, "scroll")):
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
    print("  --- %s ---" % name)
    t0 = time.time()
    seq = []
    for k in range(12):
        P.summon_enemy()
        LC.settle(timeout=1.2, need=0.25)
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if me and them:
            d, dot = LC.dir_facing(me, them)
            LC.face(act, d)
        LC.release(act); time.sleep(0.10)
        h0 = HT.read_pair(); v0 = h0[1] if h0 else None
        H.press(act, idx)
        time.sleep(1.0)
        LC.settle(timeout=1.0, need=0.25)
        h1 = HT.read_pair(); v1 = h1[1] if h1 else None
        dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
        dt = round(time.time() - t0, 1)
        ok = dmg > 0.0015
        seq.append((dt, round(dmg, 4), ok))
        print("    t=%5.1f dmg=%.4f %s" % (dt, dmg, "HIT" if ok else "-"))
    hits = [x for x in seq if x[2]]
    gaps = [round(hits[i+1][0]-hits[i][0], 1) for i in range(len(hits)-1)]
    print("    hits %d/12 gaps %s" % (len(hits), gaps))
H.release_stick(act, 0.5)
