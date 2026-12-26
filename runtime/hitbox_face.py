"""三元朝向实验：静止 / 背身 / 面向，定案「技能判定到底跟不跟朝向」。

`hitbox_shape2.py` 测出 skill2 在 0.6~2.2 全部「背身命中、正面落空」。
这个结论太反直觉，必须先排除三个替代解释：

  H1 朝向真的重要，且判定在角色**身后**
  H2 朝向不重要 —— 只是 front 通道的「走回去」这一步把技能打断了
  H3 朝向不重要 —— 技能有前摇位移，落点在起手时角色朝向的前方

判法：**同一个距离，三种朝向姿态**各打两发
  static  复位 + 召唤 → 不动方向键 → 开火（朝向 = 上局遗留）
  back    复位 + 召唤 → 朝背离走 1 步 → 开火
  front   复位 + 召唤 → 朝背离走 1 步 → 再朝敌人走 1 步 → 开火（净距离 ≈ 不变）

关键：**back 与 front 的净距离都被调到 target ± tol**，且都是「走完两步再打」，
所以「移动打断技能起手」这个解释在 back/front 间被消掉。
若 static 也命中 → 说明朝向不重要（H2 成立，skill2 只是前面那次刚好运气差）。

用法：
    py hitbox_face.py --acts 11 --dists 0.8,1.6
    py hitbox_face.py --acts 10,11,12,16,21 --dists 1.0
    py hitbox_face.py --show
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
OUT = os.path.join(MODELS, "hitbox_face.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

HIT_EPS = 0.0015
TOL = 0.22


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


def tap_dir(act, idx, hold=0.10):
    act.send("act1 %d" % idx)
    time.sleep(hold)
    act.send("act1 8")
    time.sleep(0.14)


def away_dir():
    s = PM.read()
    opp_right = s["opp"][0] >= s["self"][0]
    return 6 if opp_right else 2


def to_dir():
    return 2 if away_dir() == 6 else 6


def fire(act, idx, wait=1.55):
    h0 = hp_opp()
    act.send("act1 %d" % idx)
    time.sleep(wait)
    act.send("act1 8")
    time.sleep(0.25)
    h1 = hp_opp()
    return h0 - h1


def tune(act, target):
    """用 away/to 两种方向把距离调到 target，返回实际距离。"""
    for _ in range(40):
        d = PM.read()["dist"]
        if abs(d - target) <= TOL:
            return d
        tap_dir(act, away_dir() if d < target else to_dir())
    return PM.read()["dist"]


def pose(act, target, mode):
    """把角色调到 target 距离，并按 mode 决定最后一步方向。"""
    if mode == "static":
        # 不动方向键：只靠 summon 后的默认距离
        return PM.read()["dist"]
    # 先到 target + 0.5（净距离留位移余量）
    tune(act, target + 0.5)
    if mode == "back":
        tap_dir(act, away_dir())          # 最后一步：背离
    else:
        tap_dir(act, to_dir())            # 最后一步：面向
    d = PM.read()["dist"]
    if abs(d - target) > TOL + 0.25:
        d = tune(act, target)
    return d


def trial(act, idx, target, mode, wait):
    reset()
    summon()
    d = pose(act, target, mode)
    dmg = fire(act, idx, wait)
    return {"d": round(float(d), 3), "dmg": round(float(dmg), 4),
            "hit": bool(dmg > HIT_EPS), "mode": mode, "target": target}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="11")
    ap.add_argument("--dists", default="0.8,1.6")
    ap.add_argument("--wait", type=float, default=1.55)
    ap.add_argument("--rep", type=int, default=2)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    if args.show:
        with open(OUT, "r", encoding="utf-8") as f:
            d = json.load(f)
        for k, v in sorted(d.get("skills", {}).items()):
            print("%-7s %s" % (k, v.get("verdict")))
            for s in v["samples"]:
                print("    %-6s target=%.2f d=%.2f dmg=%+.4f %s"
                      % (s["mode"], s["target"], s["d"], s["dmg"],
                         "HIT" if s["hit"] else "miss"))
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
            for mode in ("static", "back", "front"):
                for _r in range(args.rep):
                    try:
                        r = trial(act, idx, target, mode, args.wait)
                    except Exception as e:
                        print("  %s 出错 %s" % (mode, e))
                        continue
                    samples.append(r)
                    print("  %-6s target=%.2f d=%.2f dmg=%+.4f %s"
                          % (mode, target, r["d"], r["dmg"],
                             "HIT" if r["hit"] else "miss"), flush=True)

        def rate(mode):
            s = [x for x in samples if x["mode"] == mode]
            return (sum(1 for x in s if x["hit"]), len(s))

        rs, rb, rf = rate("static"), rate("back"), rate("front")
        if rb[0] and not rf[0] and not rs[0]:
            v = "朝向相关：背身中 / 正面与静止都不中（判定在身后）"
        elif rb[0] and rf[0] and rs[0]:
            v = "朝向无关：三种姿态都中（圆形 AOE）"
        elif rb[0] and rs[0] and not rf[0]:
            v = "背身+静止中、正面不中 → 疑似「走回一步打断起手」或前方判定"
        elif rf[0] and not rb[0]:
            v = "正面中、背身不中 → 前方判定"
        elif not any(x["hit"] for x in samples):
            v = "全部落空（该距离超出射程）"
        else:
            v = "数据不齐：static %d/%d back %d/%d front %d/%d" % (
                rs[0], rs[1], rb[0], rb[1], rf[0], rf[1])
        print("  → %s" % v)
        out["skills"][name] = {"act": idx, "verdict": v, "samples": samples}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

    print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
