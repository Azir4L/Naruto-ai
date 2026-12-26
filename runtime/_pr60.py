# -*- coding: utf-8 -*-
"""★ 测通灵(15) / 密卷(16) 在训练场到底能不能打出伤害。

背景：动作分布里 `summon 0 条 / extra 0 条 / substitute 0 条`，`scroll` 只有 8 条。
`extra` 是 nrtact.c 按钮表里的「备用（按钮环内侧安全区）」，不是真技能 ——
所以只有 15/16 值得测。

手法（照 lp_cal 的受控流程）：
  1) 开无尽火力 + 关敌人攻击 + 禁止回复
  2) 每次：复位 → 回中场 → 召唤敌人（保证贴身）→ 面向敌人 → 抬杆
     → h0 = 血量 → 按 act1 <idx> → 等 1.6 s → h1
  3) 每个动作重复 5 次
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

def one(idx, name, reps=5):
    out = []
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
        LC.release(act)
        time.sleep(0.15)
        h0 = HT.read_pair()
        v0 = h0[1] if h0 else None
        H.press(act, idx)
        time.sleep(1.6)
        LC.settle(timeout=2.5, need=0.4)
        h1 = HT.read_pair()
        v1 = h1[1] if h1 else None
        d = None if (v0 is None or v1 is None) else round(v0 - v1, 4)
        st2 = PL.read() or {}
        out.append(d)
        print("  %-8s #%d dist=%s dmg=%s" % (name, k, round(st2.get("dist") or -1, 3), d))
    good = [x for x in out if x and x > 0.0015]
    print("  -> %s n=%d hit=%d dmg=%.4f" % (name, len(out), len(good), sum(good)))
    return out

print("\n=== summon (act1 15, 通灵 L) ===")
a = one(15, "summon")
print("\n=== scroll (act1 16, 密卷 K) ===")
b = one(16, "scroll")
H.release_stick(act, 0.5)
print("\nsummon", a)
print("scroll", b)
