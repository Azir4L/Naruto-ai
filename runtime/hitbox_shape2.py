"""判定框形状 + **最小距离下限**：同一距离、正背双通道实测。

上一版（`hitbox_shape.py`）的设计缺陷
--------------------------------------
它用「从贴身朝背离走 n 步」得到背身样本、「再回身走一步」得到正面样本。
但**回身那一步同时缩短了距离**，于是「正面 miss」到底是朝向问题还是距离问题
分不清。skill2 那组（背 d=1.03 HIT / 正 d=0.61 miss）就是被这个缺陷污染的。

本版改为「同一目标距离，两条独立通道」：
  * **back 通道**：贴身出发 → 朝背离方向走，直到 dist ≈ target（朝向 = 背离）
  * **front 通道**：先朝背离走到 dist ≈ target + 2.0 → 再朝敌人走回 target（朝向 = 面向）
两次都在 `|dist - target| < tol` 时才开火，因此朝向是唯一变量。

顺带产出**最小命中距离**：从 target 很小的位置开始，记录第一次命中的距离。

用法：
    py hitbox_shape2.py --acts 10,11,12,21,16 --dists 0.3,0.6,1.0,1.5,2.0,2.5
    py hitbox_shape2.py --acts 11 --dists 0.4,0.8,1.2 --tol 0.18
    py hitbox_shape2.py --show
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
OUT = os.path.join(MODELS, "hitbox_shape2.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

HIT_EPS = 0.0015
STEP = 0.10          # 单步按住时长（约 0.5 身位）
TOL = 0.20           # 距离容差
MAX_STEP = 60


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


def step(act, idx, hold=STEP):
    act.send("act1 %d" % idx)
    time.sleep(hold)
    act.send("act1 8")
    time.sleep(0.10)


def which_way(away=True):
    """对手在 +x 侧时：远离=6(W)，靠近=2(E)；反之对调。"""
    s = PM.read()
    opp_right = s["opp"][0] >= s["self"][0]
    if away:
        return 6 if opp_right else 2
    return 2 if opp_right else 6


def walk_to_dist(act, target, away=True, tol=TOL):
    """朝目标距离走（away=True 表示出发时距离小于 target）。"""
    n = 0
    while n < MAX_STEP:
        d = PM.read()["dist"]
        if abs(d - target) <= tol:
            return d
        # 已经越过目标 → 反向
        if (away and d > target + tol) or ((not away) and d < target - tol):
            away = not away
        step(act, which_way(away))
        n += 1
    return PM.read()["dist"]


def fire(act, idx, wait=1.55):
    h0 = hp_opp()
    act.send("act1 %d" % idx)
    time.sleep(wait)
    act.send("act1 8")
    time.sleep(0.25)
    h1 = hp_opp()
    return h0 - h1


def trial(act, idx, target, facing, wait=1.55):
    """facing = 'back'（背离对手开火）/ 'front'（面向对手开火）。"""
    reset()
    summon()
    if facing == "back":
        d = walk_to_dist(act, target, away=True)
    else:
        # 先退到 target+2.0，再朝对手走回来
        walk_to_dist(act, target + 2.0, away=True)
        d = walk_to_dist(act, target, away=False)
    dmg = fire(act, idx, wait)
    return {"d": round(float(d), 3), "dmg": round(float(dmg), 4),
            "hit": bool(dmg > HIT_EPS), "facing": facing}


def summarise(samples):
    """按距离分组，看同一距离下 back / front 谁中。"""
    rows = []
    for s in samples:
        rows.append(s)
    back = [s for s in rows if s["facing"] == "back" and s["hit"]]
    front = [s for s in rows if s["facing"] == "front" and s["hit"]]
    bmiss = [s for s in rows if s["facing"] == "back" and not s["hit"]]
    fmiss = [s for s in rows if s["facing"] == "front" and not s["hit"]]
    if not rows:
        return "无样本", None, None
    # 最小命中距离（不分朝向）
    hits = sorted([s["d"] for s in rows if s["hit"]])
    min_hit = hits[0] if hits else None
    # 同距离对照：front 命中但 back 落空的距离
    decisive = []
    for s in front:
        near = [b for b in bmiss if abs(b["d"] - s["d"]) <= 0.35]
        if near:
            decisive.append(s["d"])
    if back and front and not decisive:
        shape = "圆形 AOE（正背都中）"
    elif front and not back:
        shape = "前方判定（必须面向）"
    elif back and front and decisive:
        shape = "前方判定（近距离都可中，远距离须面向）"
    elif back and not front:
        shape = "背身优先（疑似最小距离干扰，需复测）"
    else:
        shape = "本次距离内均未命中"
    return shape, min_hit, (decisive[0] if decisive else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,11,12,21,16")
    ap.add_argument("--dists", default="0.35,0.7,1.1,1.6,2.2,2.8")
    ap.add_argument("--tol", type=float, default=TOL)
    ap.add_argument("--wait", type=float, default=1.55)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    if args.show:
        with open(OUT, "r", encoding="utf-8") as f:
            d = json.load(f)
        for k, v in sorted(d.get("skills", {}).items()):
            print("%-7s %-34s min_hit=%s  分界=%s"
                  % (k, v["shape"], v.get("min_hit"), v.get("decisive")))
            for s in v["samples"]:
                print("    %-5s d=%.2f dmg=%+.4f %s"
                      % (s["facing"], s["d"], s["dmg"], "HIT" if s["hit"] else "miss"))
        return

    rd = S.reader()
    if rd and rd.pid() != int(S._pid_int()):
        rd.set_pid(int(S._pid_int()))

    acts = [int(x) for x in args.acts.split(",")]
    dists = [float(x) for x in args.dists.split(",")]
    try:
        with open(OUT, "r", encoding="utf-8") as f:
            out = json.load(f)
    except Exception:
        out = {"skills": {}}
    out["pid"] = int(S._pid_int())
    out["ts"] = time.time()

    act = ActClient()
    for idx in acts:
        name = NAMES.get(idx, "act%d" % idx)
        print("\n=== %s (act1 %d) ===" % (name, idx), flush=True)
        samples = []
        for target in dists:
            for facing in ("back", "front"):
                try:
                    r = trial(act, idx, target, facing, args.wait)
                except Exception as e:
                    print("  %-5s d=%.2f 出错 %s" % (facing, target, e))
                    continue
                samples.append(r)
                print("  %-5s target=%.2f  d=%.2f  dmg=%+.4f  %s"
                      % (facing, target, r["d"], r["dmg"], "HIT" if r["hit"] else "miss"),
                      flush=True)
        shape, min_hit, decisive = summarise(samples)
        print("  → %s   min_hit=%s  分界=%s" % (shape, min_hit, decisive))
        out["skills"][name] = {"act": idx, "shape": shape, "min_hit": min_hit,
                               "decisive": decisive, "samples": samples}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

    print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
