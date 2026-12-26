"""判定框「形状」实测：正面命中 vs 背身命中。

为什么需要这件事
----------------
`range_cal.json` 只测到「距离」这一个维度（`max_hit` / `min_miss`），但判定框
可能有三类形状，行为完全不同：
  * **圆形 AOE** —— 与朝向无关，背身也能打中
  * **前方扇/矩形** —— 只有面向对手才中
  * **自身环绕** —— 贴身必中、远离必空（替身/通灵常见）

判法：先贴身 → 朝**背离**方向走 k 步（角色朝向随之变成背离）→ 此时敌人就在
背后，按技能。
   背身命中  → 与朝向无关（圆形 / 自身环绕）
   背身落空  → 前方判定，必须面向对手

同一距离再走一步回身（朝敌人方向）打一发做对照，排除「这个距离本来就打不中」。

用法：
    py hitbox_shape.py --acts 10,11,12,21,16 --steps 2,4,6
    py hitbox_shape.py --acts 10 --steps 3 --show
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
OUT = os.path.join(MODELS, "hitbox_shape.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

HIT_EPS = 0.0015
STEP_HOLD = 0.10          # 每步约 0.5 身位
WALK_AWAY = 6             # 背离方向（-x）


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset():
    R.tap(*P.HUD_RESET)
    time.sleep(1.9)


def summon():
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.6)
    time.sleep(1.0)


def step(act, idx, hold=STEP_HOLD):
    act.send("act1 %d" % idx)
    time.sleep(hold)
    act.send("act1 8")
    time.sleep(0.10)


def fire(act, idx, wait=1.55):
    h0 = hp_opp()
    act.send("act1 %d" % idx)
    time.sleep(wait)
    act.send("act1 8")
    time.sleep(0.25)
    h1 = hp_opp()
    return h0 - h1


def trial(act, idx, steps, face=True):
    """贴身 → 背离走 steps 步 → （face=True 时再回身）→ 放技能。

    返回 dict(d, dmg, hit, facing)。
    """
    reset()
    summon()
    n = 0
    for _ in range(steps):
        step(act, WALK_AWAY)
        n += 1
    if face:
        # 往回走一步：朝向变成「面向敌人」，距离略减
        step(act, 2 if WALK_AWAY == 6 else 6)
    d = PM.read()["dist"]
    dmg = fire(act, idx)
    return {"d": round(float(d), 3), "dmg": round(float(dmg), 4),
            "hit": bool(dmg > HIT_EPS), "facing": "front" if face else "back",
            "steps": steps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,11,12,21,16")
    ap.add_argument("--steps", default="2,4,6")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--wait", type=float, default=1.55)
    args = ap.parse_args()

    if args.show:
        with open(OUT, "r", encoding="utf-8") as f:
            d = json.load(f)
        for k, v in d.get("skills", {}).items():
            print("%-7s" % k, "  ".join(
                "%s@%.2f:%s" % (s["facing"], s["d"], "HIT" if s["hit"] else "miss")
                for s in v["samples"]))
        return

    rd = S.reader()
    if rd and rd.pid() != int(S._pid_int()):
        rd.set_pid(int(S._pid_int()))

    acts = [int(x) for x in args.acts.split(",")]
    steps = [int(x) for x in args.steps.split(",")]
    out = {"pid": int(S._pid_int()), "ts": time.time(), "skills": {}}

    try:
        with open(OUT, "r", encoding="utf-8") as f:
            out.update(json.load(f))
    except Exception:
        pass

    for idx in acts:
        name = NAMES.get(idx, "act%d" % idx)
        print("\n=== %s (act1 %d) ===" % (name, idx))
        samples = []
        for st in steps:
            for face in (False, True):
                try:
                    r = trial(ActClient(), idx, st, face)
                except Exception as e:
                    print("  steps=%d %s 出错 %s" % (st, "front" if face else "back", e))
                    continue
                samples.append(r)
                print("  %-5s steps=%d  d=%.2f  dmg=%+.4f  %s"
                      % (r["facing"], st, r["d"], r["dmg"], "HIT" if r["hit"] else "miss"))
                time.sleep(0.3)
        back = [s for s in samples if s["facing"] == "back" and s["hit"]]
        front = [s for s in samples if s["facing"] == "front" and s["hit"]]
        if back and not front:
            shape = "自身环绕/圆形（只背身中）"
        elif back and front:
            shape = "圆形 AOE（正背都中）"
        elif front and not back:
            shape = "前方判定（必须面向）"
        else:
            shape = "本次范围内未命中"
        print("  → %s" % shape)
        out["skills"][name] = {"act": idx, "shape": shape, "samples": samples}

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
