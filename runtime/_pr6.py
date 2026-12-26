# -*- coding: utf-8 -*-
"""决定性测试：技能释放后**延迟 delay 秒**再开始推摇杆，量 Δv 与伤害。

对照组 = 起手前就推（用户 m41993 说的方法）；其余 = 起手后 delay 秒再推。
判据：Δv 有多大、伤害掉不掉。
"""
import sys, time, threading, json, io
sys.path.insert(0, ".")
import nrtnet, autoplay as AP, pos_live as PL, nrt_hold as H
import dash_steer_trace as DS

SQ2 = 1.4142135623730951
def uv(p): return (p[0], (p[1]+p[2])/SQ2)
def hp_o():
    try:
        import htable as HT
        r = HT.read_pair(); return None if r is None else r[1]
    except Exception: return None

def hold(act, d, secs, spam=0.03):
    t0=time.time()
    while time.time()-t0 < secs:
        act.send("move %d" % d); time.sleep(spam)

def one(ex, act, nm, steer, delay, hold_s=1.0, dur=3.2, tgt=1.6):
    AP.prepare(act, reset=True, summon=True); time.sleep(0.8)
    DS.recenter(ex); d = DS.walk_to(ex, tgt)
    if d is None: return None, "walk_fail"
    st = ex.read()
    if st is None: return None, "read_fail"
    fwd = ex.dir_toward(st["self"], st["opp"])
    if fwd == 8: fwd = 2
    act.send("move %d" % fwd); time.sleep(0.20)
    p_mid = (PL.read() or {}).get("self")
    if not p_mid: act.send("act1 8"); return None, "read_fail2"
    u0,v0 = uv(p_mid); h0 = hp_o(); hp_min = h0
    trace=[]; t0=time.time()
    def sampler():
        nonlocal hp_min
        while time.time()-t0 < dur:
            pr = PL.read(); p=(pr or {}).get("self")
            if p:
                u,v = uv(p); trace.append((round(time.time()-t0,3), round(u-u0,3), round(v-v0,3)))
            hh = hp_o()
            if hh is not None: hp_min = hh if hp_min is None else min(hp_min, hh)
            time.sleep(0.04)
    th = threading.Thread(target=sampler); th.start()
    H.press(act, AP.NAME_IDX[nm])
    if steer is not None:
        while time.time()-t0 < delay: time.sleep(0.005)
        hold(act, steer, hold_s)
    th.join(); act.send("act1 8"); time.sleep(0.15)
    dmg = None if (h0 is None or hp_min is None) else round(h0-hp_min,4)
    return {"act":nm,"steer":steer,"delay":delay,"fwd":fwd,"d0":round(d,2),
            "trace":trace,"dmg":dmg}, ""

def travel(r, t_from, t_to):
    seg = [x for x in r["trace"] if t_from <= x[0] <= t_to]
    if len(seg) < 3: return None
    return round(seg[-1][2]-seg[0][2], 3), round(seg[-1][1]-seg[0][1], 3)

AP.yield_panel(6000)
act = nrtnet.ActClient(); ex = AP.Expert(act)
rows=[]
try:
    import panel as P
    P.set_switch(P.SW_INF_FIRE, True); P.set_switch(P.SW_NO_REGEN, True); P.set_switch(P.SW_ENEMY_ATK, False)
    for delay in [0.0, 0.6, 0.9, 1.2]:
        for k in range(3):
            r, why = one(ex, act, "skill3", 0, delay)
            if not r: print("  delay=%.1f FAIL %s" % (delay, why)); continue
            rows.append(r)
            tr = travel(r, delay, delay+1.0) or (None,None)
            print("  delay=%.1f #%d dmg=%-7s Δv[%.1f~%.1f]=%s  Δu=%s"
                  % (delay, k, r["dmg"], delay, delay+1.0, tr[0], tr[1]))
finally:
    try: act.close()
    except Exception: pass
    AP.resume_panel()
print("=== 汇总 ===")
import collections
g=collections.defaultdict(list)
for r in rows: g[r["delay"]].append(r)
for d in sorted(g):
    xs=g[d]
    dv=[abs((travel(x,d,d+1.0) or (0,0))[0]) for x in xs]
    dmg=sum(x["dmg"] or 0 for x in xs)/len(xs)
    print("  delay=%.1f  |Δv| %s  均伤 %.3f" % (d, [round(v,2) for v in dv], dmg))
json.dump({"rows":rows}, io.open("../models/steer_delay.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
print("-> models/steer_delay.json")
