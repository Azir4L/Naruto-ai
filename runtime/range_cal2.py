#!/usr/bin/env python
"""技能有效范围 + 受击框标定（全程内存，不用视觉）。

## 依赖
`pos_mem`（Unity Transform 世界坐标，1.0 ≈ 1 身位）+ `nrt_state`（血量）。

## 流程（每个距离点独立，靠复位清 CD）
    reset → 朝对手走 n 步 → 读 (dist, hp_opp) → 放技能 → 等 → 读 hp_opp
    dmg = hp_before - hp_after ；dmg > HIT_EPS 即命中

## 方向键（实测）
    act1 0 = N(+z)   2 = E(+x)   4 = S(−x/−z)   6 = W(−x)
复位后 self 在 x≈-3.2、opp 在 x≈+4.0 → **朝 opp 走近 = 按 E(2)**。

## 反夹墙
x 超过 ~8.7 会贴墙走不动。`walk_to()` 每步都回读坐标，位移不增就换方向点一下再试。

用法：
    py range_cal2.py --acts 9,10,11,12,17,18,19,20,21
    py range_cal2.py --acts 10 --step 0.30 --max-dist 7.0
    py range_cal2.py --hitbox          # 只测受击框（用面板指挥敌人打）
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pos_live as PM
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

OUT = os.path.join(HERE, "..", "models", "range_cal.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

HIT_EPS = 0.0015
X_WALL = 8.4


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset():
    R.tap(*P.HUD_RESET)
    time.sleep(1.9)


def step(act, idx, hold):
    act.send("act1 %d" % idx)
    time.sleep(hold)
    act.send("act1 8")
    time.sleep(0.10)


def walk_to(act, target_dist, hold=0.10, tol=0.08, max_steps=140):
    """走到指定的「距离」上（可远可近）。返回实际 dist。

    坑：旧版只会走近，当 target 比当前距离大时永远走不到，所有样本挤在
    同一个距离上 —— 那是 skill2/c1c2 数据全变成 0.90 的原因。
    """
    node = PM.read()
    d = node["dist"]
    st = 0
    while abs(d - target_dist) > tol and st < max_steps:
        before = PM.read()
        # 对手在哪个方向：x 差 > 0 说明对手在 +x 侧
        opp_right = before["opp"][0] >= before["self"][0]
        near = d <= target_dist
        if near:
            idx = 6 if opp_right else 2      # 远离对手
        else:
            idx = 2 if opp_right else 6      # 靠近对手
        if abs(before["self"][0]) > X_WALL:  # 贴墙改走纵向
            idx = 0 if st % 2 == 0 else 4
        step(act, idx, hold)
        after = PM.read()
        moved = ((after["self"][0] - before["self"][0]) ** 2 +
                 (after["self"][2] - before["self"][2]) ** 2) ** 0.5
        if moved < 0.02:                     # 卡住 → 绕一步
            step(act, 0 if st % 2 == 0 else 4, hold)
        d = after["dist"]
        st += 1
    return d


def cal_skill(act, idx, cd, step_d, max_d, wait):
    name = NAMES.get(idx, "act%d" % idx)
    print("\n=== %s (act1 %d) CD=%.0fs ===" % (name, idx, cd))
    samples = []
    # 从「贴脸」开始，逐级走远
    for k in range(0, int(max_d / step_d) + 1):
        target = k * step_d
        reset()
        d = walk_to(act, target) if target > 0.05 else PM.read()["dist"]
        h0 = hp_opp()
        act.send("act1 %d" % idx)
        time.sleep(wait)
        act.send("act1 8")
        time.sleep(0.25)
        h1 = hp_opp()
        dmg = h0 - h1
        hit = dmg > HIT_EPS
        samples.append({"d": round(d, 3), "dmg": round(dmg, 4), "hit": hit})
        print("  d=%.2f  dmg=%+.4f  %s" % (d, dmg, "HIT" if hit else "miss"))
        # 连续两次落空且已有命中 → 结束
        if not hit and sum(1 for s in samples if s["hit"]) > 0:
            if len(samples) >= 3 and not samples[-2]["hit"]:
                break
    hits = [s["d"] for s in samples if s["hit"]]
    miss = [s["d"] for s in samples if not s["hit"]]
    return {
        "max_hit": max(hits) if hits else None,
        "min_miss": min(miss) if miss else None,
        "samples": samples,
    }


def cal_hitbox(act):
    """受击框：用面板指挥「敌人」出招，逐步拉远直到我方不再掉血。
    面板第二行是敌人的动作（普攻/技能一/技能二/奥义）。"""
    print("\n=== 受击框（敌人普攻） ===")
    samples = []
    for k in range(0, 14):
        target = k * 0.25
        reset()
        d = walk_to(act, target) if target > 0.05 else PM.read()["dist"]
        h0 = S.read(validate=False, with_orbs=False)["self"]["ratio"]
        R.tap(*P.BTN_ATTACK)        # 面板「普攻」= 命令敌人普攻
        time.sleep(1.3)
        h1 = S.read(validate=False, with_orbs=False)["self"]["ratio"]
        dmg = h0 - h1
        hit = dmg > HIT_EPS
        samples.append({"d": round(d, 3), "dmg": round(dmg, 4), "hit": hit})
        print("  d=%.2f  我方掉血 %+.4f  %s" % (d, dmg, "HIT" if hit else "miss"))
        if not hit and sum(1 for s in samples if s["hit"]) > 0:
            if len(samples) >= 3 and not samples[-2]["hit"]:
                break
    hits = [s["d"] for s in samples if s["hit"]]
    return {"max_hit": max(hits) if hits else None, "samples": samples}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,11,12,17,18,19,20,21")
    ap.add_argument("--cds", default="12,10,12,4.5,4.5,4.5,4.5,4.5")
    ap.add_argument("--step", type=float, default=0.30)
    ap.add_argument("--max-dist", type=float, default=7.0)
    ap.add_argument("--wait", type=float, default=1.55)
    ap.add_argument("--hitbox", action="store_true")
    args = ap.parse_args()

    act = ActClient()
    reset()
    r = PM.read()
    print("起点 self=%s opp=%s dist=%.2f"
          % ([round(v, 2) for v in r["self"]], [round(v, 2) for v in r["opp"]], r["dist"]))

    try:
        with open(OUT, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}

    if args.hitbox:
        data["hitbox"] = cal_hitbox(act)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print("-> %s" % OUT)
        return

    acts = [int(x) for x in args.acts.split(",") if x.strip()]
    cds = [float(x) for x in args.cds.split(",")]
    data.setdefault("skills", {})

    for i, idx in enumerate(acts):
        cd = cds[i] if i < len(cds) else 5.0
        data["skills"][NAMES.get(idx, "act%d" % idx)] = cal_skill(
            act, idx, cd, args.step, args.max_dist, args.wait)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("\n=== 汇总 ===")
    for k, v in data["skills"].items():
        print("  %-7s 最远命中 %-6s 最近未命中 %s"
              % (k,
                 ("%.2f" % v["max_hit"]) if v["max_hit"] else "-",
                 ("%.2f" % v["min_miss"]) if v["min_miss"] else "-"))
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
