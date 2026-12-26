# -*- coding: utf-8 -*-
"""诊断 c3La 在「连续 move」后为何 dist 变成 3.6。

只测 c3La，逐阶段记录 self/opp/dist/dot，确认角色是走向敌人还是走开、
以及冲刺往哪个方向。
"""
import sys, os, time, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrtnet, panel as P, relaunch as R, htable as HT
import nrt_hold as H, nrt_actions as A, pos_live as PL, lp_cal as LC

SQ2 = math.sqrt(2.0)
def uv(p): return (p[0], (p[1] + p[2]) / SQ2)

def main():
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, True); P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    for k in range(3):
        for mode in ("release_only", "with_moves"):
            LC.recenter(act); R.tap(1024, 88); time.sleep(0.8); LC.settle()
            LC.walk_to(act, 0.95)
            pr = PL.read() or {}
            d, dot = LC.dir_facing(pr["self"], pr["opp"])
            LC.face(act, d); LC.release(act); LC.settle()
            pr = PL.read() or {}
            a0 = uv(pr["self"]); b0 = uv(pr["opp"])
            dist0 = pr.get("dist")
            if mode == "with_moves":
                for _ in range(6):
                    act.send("move %d" % d); time.sleep(0.03)
                time.sleep(0.10)
            pr = PL.read() or {}
            a1 = uv(pr["self"]); dist1 = pr.get("dist")
            h0 = HT.read_pair()[1]
            H.press(act, A.ACTION_NAMES.index("c3La"))
            time.sleep(1.4); LC.settle()
            pr = PL.read() or {}
            a2 = uv(pr["self"]); dist2 = pr.get("dist")
            h1 = HT.read_pair()[1]
            print("  %-12s #%d d=%d dot=%.3f" % (mode, k, d, dot))
            print("      dist %.3f -> %.3f -> %.3f   Δu(move)=%+.3f Δv(move)=%+.3f"
                  % (dist0 or -1, dist1 or -1, dist2 or -1, a1[0]-a0[0], a1[1]-a0[1]))
            print("      Δu(skill)=%+.3f Δv(skill)=%+.3f   dmg=%.4f"
                  % (a2[0]-a1[0], a2[1]-a1[1], max(0.0, float(h0)-float(h1))))
            try: act.send("act1 8")
            except Exception: pass
            time.sleep(0.4)
    act.close()

if __name__ == "__main__":
    main()
