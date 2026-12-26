# -*- coding: utf-8 -*-
"""★ 通灵/密卷的「真实分离距离」射程：不预设走位，而是**随机摆位后按距离分档**。

上一轮失败原因：想「先走远」但角色已经贴 +x 墙，away 方向被墙挡住 → 全部样本落在 dist≈0.55。
改成：每次复位 → 回中 → 召唤 → 然后**朝敌人方向走 N 拍**（N 随机），
读实际 dist，按 dist 分档记录 dmg。样本够多自然覆盖各档。
"""
import os, sys, time, random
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

def run_one(idx, name, tries=14):
    print("\n=== %s ===" % name)
    rows = []
    for k in range(tries):
        R.tap(*P.HUD_RESET, wait=2.0)
        LC.recenter(act)
        P.summon_enemy()
        LC.settle(timeout=2.5, need=0.35)
        # 朝敌人走 N 拍（N 从 0 到 12），把 dist 拉开
        n = (k * 3) % 13
        if n:
            st = PL.read() or {}
            me, them = st.get("self"), st.get("opp")
            if me and them:
                d, dot = LC.dir_facing(me, them)
                t0 = time.time()
                while time.time() - t0 < n * 0.10:
                    act.send("move %d" % d)
                    time.sleep(0.03)
                LC.release(act)
        # 再面向敌人
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if me and them:
            d2, dot = LC.dir_facing(me, them)
            LC.face(act, d2)
        LC.release(act); time.sleep(0.12)
        st = PL.read() or {}
        dist = st.get("dist")
        h0 = HT.read_pair(); v0 = h0[1] if h0 else None
        H.press(act, idx)
        time.sleep(1.7)
        LC.settle(timeout=2.2, need=0.35)
        h1 = HT.read_pair(); v1 = h1[1] if h1 else None
        dmg = 0.0 if (v0 is None or v1 is None) else max(0.0, v0 - v1)
        rows.append((round(dist or -1, 2), round(dmg, 4)))
        print("  #%2d n=%2d dist=%5.2f dmg=%.4f %s" % (k, n, dist or -1, dmg, "HIT" if dmg > 0.0015 else "-"))
    # 分档
    BANDS = [(0, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, 4.5), (4.5, 6.0), (6.0, 99)]
    print("  --- %s 分档 ---" % name)
    for lo, hi in BANDS:
        sel = [x for x in rows if lo <= x[0] < hi]
        if not sel:
            print("    %.1f-%.1f  n=0" % (lo, hi)); continue
        hits = [x for x in sel if x[1] > 0.0015]
        print("    %.1f-%.1f  n=%d hit=%d rate=%.2f dmg=%.4f"
              % (lo, hi, len(sel), len(hits), len(hits)/len(sel), sum(x[1] for x in hits)))
    return rows

r1 = run_one(15, "summon")
r2 = run_one(16, "scroll")
H.release_stick(act, 0.5)
print("\nsummon", r1)
print("scroll", r2)
