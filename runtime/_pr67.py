# -*- coding: utf-8 -*-
"""★ 测 summon(通灵) 的「动作锁定」时长：召唤之后多久角色才能重新走动。

动机：`_pr66` 的伤害曲线显示 summon 的伤害从 0.47 s 一路打到 3.36 s（约 34 拍），
分 11~12 笔、每笔 ~0.0067；而 `HOLD_TICKS["summon"]=8`（0.8 s）之后就放开
→ 后续 2.5 s 的伤害被下一招（attack）抢走，所以采集里 summon 的 per 只有
0.0227 而受控单发是 0.0951。

判据：召唤后每 0.05 s 读一次 x，看第一次出现位移的时刻。
"""
import os, sys, time
sys.path.insert(0, os.getcwd())
import relaunch as R
import panel as P
import htable as HT
import pos_live as PL
import lp_cal as LC
from nrtnet import ActClient
import nrt_hold as H

act = ActClient()
P.set_switch(P.SW_INF_FIRE, True)
P.set_switch(P.SW_ENEMY_ATK, False)
P.set_switch(P.SW_NO_REGEN, True)

def lock_probe(idx, name, reps=3, span=4.5):
    print("\n=== %s 动作锁定 ===" % name)
    for k in range(reps):
        R.tap(*P.HUD_RESET, wait=2.2)
        LC.recenter(act)
        P.summon_enemy()
        LC.settle(timeout=3.0, need=0.4)
        st = PL.read() or {}
        me, them = st.get("self"), st.get("opp")
        if me and them:
            d, dot = LC.dir_facing(me, them)
            away = (d + 4) % 8
            LC.face(act, d)
        else:
            away = 2
        LC.release(act); time.sleep(0.15)
        s0 = (PL.read() or {}).get("self")
        t0 = time.time()
        H.press(act, idx)
        first_move = None
        lastx = s0[0] if s0 else None
        while time.time() - t0 < span:
            act.send("move %d" % away)
            time.sleep(0.03)
            s = (PL.read() or {}).get("self")
            if s and lastx is not None and abs(s[0] - lastx) > 0.10:
                first_move = round(time.time() - t0, 2)
                break
            if s:
                lastx = s[0]
        LC.release(act)
        print("  #%d 首次可走 t=%s" % (k, first_move))

lock_probe(15, "summon")
lock_probe(16, "scroll")
H.release_stick(act, 0.5)
