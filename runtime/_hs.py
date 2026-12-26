# -*- coding: utf-8 -*-
"""对照：长按派生动作在「摇杆已按住」vs「摇杆已松开」下的命中率。

动机：8 局采集里 c3La 15 次全 0（dist 0.58~1.44、dot 0.96~1.0，按 lp_cal 标定都该中），
而 lp_cal 单独测是 16/16。两者唯一差别是采集时前面几拍都是 move_*（摇杆一直按住），
lp_cal 起手前显式 release(act) = act1 8 + 0.32s 空档。
"""
import sys, os, time, json, math
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import nrtnet, panel as P, relaunch as R, htable as HT
import nrt_hold as H, nrt_actions as A, pos_live as PL, lp_cal as LC

ACTS = ["c3La", "c1La"]
REPS = 6

def main():
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    out = []
    for nm in ACTS:
        idx = A.ACTION_NAMES.index(nm)
        for mode in ("release", "held"):
            for k in range(REPS):
                LC.recenter(act)
                R.tap(1024, 88); time.sleep(0.8)
                LC.settle()
                LC.walk_to(act, 0.95)
                pr = PL.read()
                d, dot = LC.dir_facing(pr["self"], pr["opp"])
                LC.face(act, d)
                LC.release(act)
                LC.settle()
                if mode == "held":
                    # 模拟采集：转向那一拍用 move（按住不放），不再抬杆
                    for _ in range(6):
                        act.send("move %d" % d)
                        time.sleep(0.03)
                    time.sleep(0.10)
                h0 = HT.read_pair()[1]
                H.press(act, idx)
                time.sleep(1.4)
                LC.settle()
                h1 = HT.read_pair()[1]
                dist = (PL.read() or {}).get("dist")
                dmg = max(0.0, float(h0) - float(h1))
                print("  %-5s %-8s #%d dist=%.3f dot=%.3f dmg=%.4f"
                      % (nm, mode, k, dist or -1, dot, dmg))
                out.append({"act": nm, "mode": mode, "dist": dist, "dot": dot, "dmg": dmg})
                try:
                    act.send("act1 8")
                except Exception:
                    pass
                time.sleep(0.35)
    act.close()
    agg = {}
    for r in out:
        k = (r["act"], r["mode"])
        a = agg.setdefault(k, {"n": 0, "hit": 0, "dmg": 0.0})
        a["n"] += 1
        if r["dmg"] > 0.005:
            a["hit"] += 1
        a["dmg"] += r["dmg"]
    print("\n%-6s %-8s %4s %4s %8s" % ("act", "mode", "n", "hit", "dmg"))
    for (nm, m), a in sorted(agg.items()):
        print("%-6s %-8s %4d %4d %8.4f" % (nm, m, a["n"], a["hit"], a["dmg"]))
    json.dump(out, open(os.path.join(ROOT, "models", "hold_stick.json"), "w"),
              ensure_ascii=False, indent=1)
    print("-> models/hold_stick.json")

if __name__ == "__main__":
    main()
