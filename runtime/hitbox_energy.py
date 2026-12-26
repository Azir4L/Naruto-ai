"""技能「交替命中」的真因：能量 / 资源门控。

## 现象（`hitbox_face.py` 实测，同一姿态连打两次）
```
static d=0.55  HIT  →  miss
back   d=0.78  HIT  →  miss
front  d=0.88  HIT  →  miss
static d=0.55  miss →  HIT
back   d=1.67  miss →  HIT
front  d=1.69  miss →  HIT
```
**朝向、距离都没变，命中却在「中/不中」之间严格交替。**
这不是判定框问题，是**资源门控**：`skill2`（惊蛰破阵曲）消耗能量，一次放完
能量见底，第二次起手被吞掉。

## 推论（推翻此前三条结论）
1. `hitbox_shape.py` 的「skill2 只背身命中」= **伪影**（back 通道先跑，能量够；front 后跑，能量空）。
2. `range_cal2.py` 里 skill2 的 `max_hit=3.84` 也是伪影（每档先复位，但能量不一定回满）。
3. 任何「同一姿态连打多发的射程扫描」都会得到锯齿状数据 —— **每次开火前必须
   确认能量充足，或强制用普攻/等待回能**。

## 本脚本做什么
A. **连续 6 发**，不移动不复位，看是否严格交替（每发读 `orb_mem` 与血量）。
B. **普攻补能**：连打 3 发后插入 N 段普攻（每段 +1/8 能量），再看能否连中。
C. **等待回能**：连打 3 发后静置 3 / 6 / 9 s，再看命中恢复情况。

用法：
    py hitbox_energy.py --act 11 --test a
    py hitbox_energy.py --act 11 --test b --hits 3 --attack 8
    py hitbox_energy.py --act 11 --test c --hits 3 --waits 3,6,9
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pos_live as PM
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "hitbox_energy.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         16: "scroll", 21: "c3a"}
HIT_EPS = 0.0015


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def orbs():
    try:
        import orb_mem
        return orb_mem.get()
    except Exception:
        return None


def reset():
    R.tap(*P.HUD_RESET)
    time.sleep(1.9)


def summon():
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.6)
    time.sleep(1.0)


def fire(act, idx, wait=1.55):
    h0 = hp_opp()
    act.send("act1 %d" % idx)
    time.sleep(wait)
    act.send("act1 8")
    time.sleep(0.25)
    return h0 - hp_opp()


def attack_n(act, n, hold=0.14):
    """普攻 n 段（每段 +1/8 能量）。"""
    for _ in range(n):
        act.send("act1 9")
        time.sleep(hold)
        act.send("act1 8")
        time.sleep(0.18)


def trial(act, target, mode, hold=0.10, tol=0.22):
    reset()
    summon()
    # 调到目标距离
    for _ in range(40):
        d = PM.read()["dist"]
        if abs(d - target) <= tol:
            break
        s = PM.read()
        opp_right = s["opp"][0] >= s["self"][0]
        away = 6 if opp_right else 2
        toward = 2 if away == 6 else 6
        act.send("act1 %d" % (away if d < target else toward))
        time.sleep(hold)
        act.send("act1 8")
        time.sleep(0.14)
    return PM.read()["dist"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=11)
    ap.add_argument("--test", default="a", choices=["a", "b", "c"])
    ap.add_argument("--dist", type=float, default=1.0)
    ap.add_argument("--hits", type=int, default=3)
    ap.add_argument("--attack", type=int, default=8)
    ap.add_argument("--waits", default="3,6,9")
    args = ap.parse_args()

    rd = S.reader()
    if rd and rd.pid() != int(S._pid_int()):
        rd.set_pid(int(S._pid_int()))
    act = ActClient()
    name = NAMES.get(args.act, "act%d" % args.act)

    out = {"pid": int(S._pid_int()), "ts": time.time(), "act": args.act,
           "name": name, "test": args.test, "rows": []}

    print("=== %s (act1 %d)  test=%s  dist=%.2f ===" % (name, args.act, args.test, args.dist))

    if args.test == "a":
        d = trial(act, args.dist, "static")
        print("  就位 d=%.2f，连打 6 发（不复位不移动）…" % d)
        for i in range(6):
            o0 = orbs()
            dmg = fire(act, args.act)
            o1 = orbs()
            row = {"i": i, "dmg": round(float(dmg), 4), "hit": bool(dmg > HIT_EPS),
                   "orb0": o0, "orb1": o1}
            out["rows"].append(row)
            print("    #%d dmg=%+.4f %-4s  orb %s→%s"
                  % (i, dmg, "HIT" if row["hit"] else "miss", o0, o1), flush=True)

    elif args.test == "b":
        for n_atk in (0, args.attack):
            d = trial(act, args.dist, "static")
            print("  就位 d=%.2f，先连打 %d 发（清能量），再普攻 %d 段，再打 2 发"
                  % (d, args.hits, n_atk))
            for i in range(args.hits):
                dmg = fire(act, args.act)
                out["rows"].append({"phase": "drain", "i": i, "atk": n_atk,
                                    "dmg": round(float(dmg), 4),
                                    "hit": bool(dmg > HIT_EPS)})
            if n_atk:
                attack_n(act, n_atk)
            for i in range(2):
                dmg = fire(act, args.act)
                row = {"phase": "after", "i": i, "atk": n_atk,
                       "dmg": round(float(dmg), 4), "hit": bool(dmg > HIT_EPS)}
                out["rows"].append(row)
                print("    普攻%d段后 #%d dmg=%+.4f %s"
                      % (n_atk, i, dmg, "HIT" if row["hit"] else "miss"), flush=True)

    else:  # c
        for w in [float(x) for x in args.waits.split(",")]:
            d = trial(act, args.dist, "static")
            print("  就位 d=%.2f，连打 %d 发，静置 %.0f s，再打 2 发" % (d, args.hits, w))
            for i in range(args.hits):
                dmg = fire(act, args.act)
                out["rows"].append({"phase": "drain", "i": i, "wait": w,
                                    "dmg": round(float(dmg), 4),
                                    "hit": bool(dmg > HIT_EPS)})
            time.sleep(w)
            for i in range(2):
                dmg = fire(act, args.act)
                row = {"phase": "after", "i": i, "wait": w,
                       "dmg": round(float(dmg), 4), "hit": bool(dmg > HIT_EPS)}
                out["rows"].append(row)
                print("    等%.0fs后 #%d dmg=%+.4f %s"
                      % (w, i, dmg, "HIT" if row["hit"] else "miss"), flush=True)

    hits = [r for r in out["rows"] if r["hit"]]
    print("\n命中 %d / %d" % (len(hits), len(out["rows"])))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
