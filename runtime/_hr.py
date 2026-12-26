# -*- coding: utf-8 -*-
"""验证 nrt_hold.press 的抬杆修复：完全模拟采集路径（只发 move，不抬杆），
让 press() 自己负责抬杆。"""
import sys, os, time, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import nrtnet, panel as P, relaunch as R, htable as HT
import nrt_hold as H, nrt_actions as A, pos_live as PL, lp_cal as LC

REPS = 4
def main():
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, True); P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    out = []
    for nm in ("c3La", "c1La"):
        idx = A.ACTION_NAMES.index(nm)
        for k in range(REPS):
            LC.recenter(act); R.tap(1024, 88); time.sleep(0.8); LC.settle()
            LC.walk_to(act, 0.95)
            pr = PL.read(); d, dot = LC.dir_facing(pr["self"], pr["opp"])
            LC.face(act, d); LC.release(act); LC.settle()
            # ★ 模拟采集：摇杆一直按住（不发 act1 8），让 press() 内部抬
            for _ in range(6):
                act.send("move %d" % d); time.sleep(0.03)
            time.sleep(0.10)
            h0 = HT.read_pair()[1]
            H.press(act, idx)          # ← 内部应有 RELEASE_GAP 抬杆
            time.sleep(1.4); LC.settle()
            h1 = HT.read_pair()[1]
            dist = (PL.read() or {}).get("dist")
            dmg = max(0.0, float(h0) - float(h1))
            print("  %-5s #%d dist=%.3f dot=%.3f dmg=%.4f" % (nm, k, dist or -1, dot, dmg))
            out.append({"act": nm, "dist": dist, "dot": dot, "dmg": dmg})
            try: act.send("act1 8")
            except Exception: pass
            time.sleep(0.35)
    act.close()
    agg = {}
    for r in out:
        a = agg.setdefault(r["act"], {"n": 0, "hit": 0, "dmg": 0.0})
        a["n"] += 1; a["hit"] += (r["dmg"] > 0.005); a["dmg"] += r["dmg"]
    print("\n%-6s %4s %4s %8s" % ("act", "n", "hit", "dmg"))
    for nm, a in sorted(agg.items()):
        print("%-6s %4d %4d %8.4f" % (nm, a["n"], a["hit"], a["dmg"]))
    json.dump(out, open(os.path.join(ROOT, "models", "hold_release_fix.json"), "w"),
              ensure_ascii=False, indent=1)
    print("-> models/hold_release_fix.json")

if __name__ == "__main__":
    main()
