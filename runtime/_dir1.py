# -*- coding: utf-8 -*-
"""★ 验证「通灵是方向型（DIR）」：面向 vs 背向，同一距离各 6 次。

用户 m45608：「通灵buff实战几乎无作用，关键在于通灵的范围」。
从官方表查出来当前装备的 猿魔 92005 是 DIR:向前方 型（"向前方打出强力的组合攻击"），
射程实测 ~1.8。若它真的需要朝向，则背向应当显著掉命中率 —— 这决定了
`FACING_ALSO` 要不要把 summon 加进去（现在只有 ult_a/b/c）。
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

def one(idx, facing, reps=6):
    hits, dmgs, dists = 0, [], []
    for k in range(reps):
        R.tap(*P.HUD_RESET, wait=2.0)
        LC.recenter(act)
        P.summon_enemy()
        LC.settle(timeout=2.5, need=0.35)
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if not (me and them):
            continue
        d, dot = LC.dir_facing(me, them)
        if not facing:
            d = (d + 4) % 8          # 背向
        LC.face(act, d)
        LC.release(act); time.sleep(0.12)
        st2 = PL.read() or {}
        dist = st2.get("dist")
        h0 = HT.read_pair(); v0 = h0[1] if h0 else None
        H.press(act, idx)
        time.sleep(1.8)
        LC.settle(timeout=2.2, need=0.35)
        h1 = HT.read_pair(); v1 = h1[1] if h1 else None
        dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
        if dmg > 0.0015: hits += 1
        dmgs.append(round(dmg, 4)); dists.append(round(dist or -1, 2))
        print("   %s #%d dist=%.2f dmg=%.4f %s" % ("FACE" if facing else "BACK", k, dist or -1, dmg, "HIT" if dmg > 0.0015 else "-"))
    print("  >>> %s  hit %d/%d  forces=%s dists=%s"
          % ("FACE" if facing else "BACK", hits, reps, dmgs, dists))
    return hits, reps, dmgs

print("\n=== summon(15) 面向 ===")
f1 = one(15, True)
print("\n=== summon(15) 背向 ===")
f2 = one(15, False)
print("\n=== scroll(16) 面向 ===")
s1 = one(16, True)
print("\n=== scroll(16) 背向 ===")
s2 = one(16, False)
H.release_stick(act, 0.5)
print("\n=== 汇总 ===")
print("  summon FACE %d/%d  BACK %d/%d" % (f1[0], f1[1], f2[0], f2[1]))
print("  scroll FACE %d/%d  BACK %d/%d" % (s1[0], s1[1], s2[0], s2[1]))
