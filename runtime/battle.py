#!/usr/bin/env python
"""实战（训练教官 / 决斗场）采集与对战：**不复位、不召唤**。

## 与训练场的根本差别（用户 m15261 原话）
    「教官不能复位，和真人决斗场规则一样，只是对手是 ai」
→ 训练场的 `prepare()`（复位 + 改变敌人位置）在实战里**全部不能调**。

## 这一版靠什么决策
`pos_mem` 读双方世界坐标（1.0 ≈ 1 身位），配合 `models/range_cal.json` 的实测范围：
    在射程内 → 放技能（按伤害/冷却排序）
    射程外   → 朝对手走
这就是「走位躲避 / 技能追杀」的最小实现，也是 S5 BC 的数据来源。

## 用法
    py battle.py --enter                    # 从决斗场主页自动进「模拟挑战」并开打
    py battle.py --act                      # 当前已在战斗里，直接开打
    py battle.py --act --policy range --secs 60
    py battle.py --act --policy random --secs 30
    py battle.py --watch 10                 # 只看不做：打印 10 秒的状态
    py battle.py --leave                    # 从战斗里退出到决斗场主页
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
import pos_mem as PM
import relaunch as R
import shot

CAP = os.path.join(HERE, "..", ".cap")
MODELS = os.path.join(HERE, "..", "models")
HIT_EPS = 0.0015

# 决斗场主页 → 修炼宝典 → 模拟挑战 → 开始挑战 → 出战
T_DUEL_OPEN = (2392, 746)
T_MONI = (200, 600)
T_START = (2116, 1188)
T_DEPLOY = (2060, 1184)

# 战斗内退出
T_QUIT = (56, 420)
T_CONFIRM = (488, 894)

# 实测射程（训练场标定，单位=身位）。None 表示「未测出上限」。
RANGE = {
    "skill1": 2.47,
    "skill2": 3.84,
    "skill3": 2.76,
    "c1a": 3.00,
    "c1c2": 1.04,
    "c2a": 0.90,
    "c3c2": 3.85,
    "c3a": 3.85,
    "attack": 0.90,
}
# 粗略收益排序（伤害 × 命中率），用于「在射程内该放哪个」
DMG_RANK = ["c3c2", "c3a", "c1a", "skill1", "skill3", "skill2", "c1c2", "c2a", "attack"]

DIR = {"N": 0, "NE": 1, "E": 2, "SE": 3, "S": 4, "SW": 5, "W": 6, "NW": 7}
ACT_IDX = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
           13: "sub", 15: "summon", 16: "scroll",
           17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
NAME_IDX = {v: k for k, v in ACT_IDX.items()}


def load_range():
    """优先用 range_cal.json 的实测值，退回内置表。"""
    try:
        with open(os.path.join(MODELS, "range_cal.json"), "r", encoding="utf-8") as f:
            d = json.load(f).get("skills", {})
    except Exception:
        return dict(RANGE)
    out = dict(RANGE)
    for k, v in d.items():
        if v.get("max_hit"):
            out[k] = float(v["max_hit"])
    return out


class Act:
    def __init__(self):
        from nrtnet import ActClient
        self.c = ActClient()

    def act(self, idx):
        self.c.send("act1 %d" % idx)

    def move(self, d, secs=0.35):
        self.c.send("act1 %d" % DIR[d])
        time.sleep(secs)
        self.c.send("act1 8")

    def close(self):
        try:
            self.c.send("act1 8")
        except Exception:
            pass


# ------------------------------------------------------------------ 决策

def pick_action(dist, rng, cd_ready, combo_min_gap=0.0):
    """距离 → 动作。返回动作名。

    · dist > 最远射程 → 走过去
    · 射程内 → 按 DMG_RANK 取第一个「够得着且不在 CD」的
    · 都不行 → 继续走位（贴近一点用短手技能）
    """
    reach = [(n, rng[n]) for n in DMG_RANK if n in rng]
    reach = [(n, r) for n, r in reach if dist <= r]
    for n, r in reach:
        if cd_ready.get(n, True):
            return n
    # 够不着的 → 靠近
    return "approach"


def dir_toward(me, op):
    """从 self 指向 opp 的八向名。"""
    dx = op[0] - me[0]
    dz = op[2] - me[2]
    if abs(dx) < 0.15 and abs(dz) < 0.15:
        return None
    ang = None
    # Unity: +x = 前右，+z = 内；映射到 act1 的 0..7（0=N(+z) 2=E(+x) 4=S(-x) 6=W(-x)）
    if abs(dx) >= abs(dz):
        if dx > 0:
            ang = "E"
        else:
            ang = "W"
    else:
        if dz > 0:
            ang = "N"
        else:
            ang = "S"
    return ang


def dir_away(me, op):
    d = dir_toward(me, op)
    if d is None:
        return None
    return {"E": "W", "W": "E", "N": "S", "S": "N",
            "NE": "SW", "SW": "NE", "SE": "NW", "NW": "SE"}.get(d, d)


def read_state():
    st = S.read(validate=False, with_orbs=False)
    try:
        pr = PM.read()
        dist = pr["dist"]
        me, op = pr["self"], pr["opp"]
    except Exception:
        dist, me, op = None, None, None
    return {"hp_s": st["self"]["ratio"], "hp_o": st["opp"]["ratio"],
            "dist": dist, "self": me, "opp": op}


# ------------------------------------------------------------------ 主循环

def fight(policy="range", secs=60.0, hz=10.0, tag="battle", verbose=True):
    act = Act()
    rng = load_range()
    os.makedirs(CAP, exist_ok=True)
    path = os.path.join(CAP, "battle-%s%s.jsonl"
                        % (time.strftime("%m%d-%H%M%S"), ("-" + tag) if tag else ""))
    f = open(path, "w", encoding="utf-8")

    # 冷却自管（内存 CD 只定位到 skill1/2/3，连招用保守值）
    CD = {"skill1": 12.0, "skill2": 10.0, "skill3": 12.0,
          "c1a": 4.5, "c1c2": 4.5, "c2a": 4.5, "c3c2": 4.5, "c3a": 4.5,
          "attack": 0.25}
    ready_at = {}
    st0 = read_state()
    prev_o = st0["hp_o"]
    t0 = time.time()
    period = 1.0 / max(1.0, hz)
    n = 0
    dealt = taken = hits = 0
    try:
        import orb_mem as OM
    except Exception:
        OM = None

    while time.time() - t0 < secs:
        now = time.time()
        st = read_state()
        if st["dist"] is None:
            act.move("E", 0.2)
            time.sleep(period)
            continue

        cd_ready = {k: ready_at.get(k, 0.0) <= now for k in CD}

        if policy == "range":
            a = pick_action(st["dist"], rng, cd_ready)
        elif policy == "approach":
            a = "approach"
        elif policy == "retreat":
            a = "retreat"
        else:
            import random
            a = random.choice(list(NAME_IDX))

        if a == "approach":
            d = dir_toward(st["self"], st["opp"])
            if d:
                act.move(d, 0.22)
            else:
                act.act(8)
        elif a == "retreat":
            d = dir_away(st["self"], st["opp"])
            if d:
                act.move(d, 0.22)
            else:
                act.act(8)
        else:
            idx = NAME_IDX.get(a)
            if idx is not None:
                act.act(idx)
                ready_at[a] = now + CD.get(a, 4.5)

        time.sleep(period)
        st2 = read_state()
        dd = max(0.0, prev_o - st2["hp_o"]) if st2["hp_o"] is not None else 0.0
        dtk = max(0.0, st["hp_s"] - st2["hp_s"]) if st2["hp_s"] is not None else 0.0
        dealt += dd
        taken += dtk
        hit = dd > HIT_EPS
        if hit:
            hits += 1
        orbs = None
        if OM is not None:
            try:
                orbs = OM.get()
            except Exception:
                pass
        rec = {"t": round(now - t0, 3), "i": n, "policy": policy,
               "hp_s": round(st2["hp_s"], 4), "hp_o": round(st2["hp_o"], 4),
               "dist": round(st["dist"], 3) if st["dist"] is not None else None,
               "action": a, "dmg_dealt": round(dd, 5), "dmg_taken": round(dtk, 5),
               "orbs": orbs,
               "self": [round(v, 3) for v in st["self"]] if st["self"] else None,
               "opp": [round(v, 3) for v in st["opp"]] if st["opp"] else None}
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        prev_o = st2["hp_o"] if st2["hp_o"] is not None else prev_o
        n += 1

        if verbose and n % 20 == 0:
            print("  [%3d] %-8s d=%-5s self %.3f opp %.3f 伤害 %.3f 命中 %d"
                  % (n, a, ("%.2f" % st["dist"]) if st["dist"] else "-",
                     st2["hp_s"], st2["hp_o"], dealt, hits))
        if st2["hp_o"] is not None and st2["hp_o"] <= 0.002:
            print("  对手血空")
            break
        if st2["hp_s"] is not None and st2["hp_s"] <= 0.002:
            print("  我方血空")
            break

    act.close()
    f.close()
    dur = time.time() - t0
    print("=== battle 采集 ===")
    print("policy %s  步 %d  用时 %.1fs  %.2f 步/s" % (policy, n, dur, n / max(dur, 1e-6)))
    print("总伤害 %.4f  受伤 %.4f  命中 %d 步" % (dealt, taken, hits))
    print("-> %s" % path)
    return {"steps": n, "dealt": dealt, "taken": taken, "hits": hits, "path": path}


def watch(secs=10.0):
    t0 = time.time()
    while time.time() - t0 < secs:
        st = read_state()
        print("t=%4.1f  self %.3f  opp %.3f  dist %s  self_pos %s  opp_pos %s"
              % (time.time() - t0, st["hp_s"], st["hp_o"],
                 ("%.2f" % st["dist"]) if st["dist"] is not None else "-",
                 [round(v, 2) for v in st["self"]] if st["self"] else "-",
                 [round(v, 2) for v in st["opp"]] if st["opp"] else "-"))
        time.sleep(0.5)


def enter(verbose=True):
    """决斗场主页 → 模拟挑战 → 出战。"""
    R.tap(*T_DUEL_OPEN, wait=2.6)
    R.tap(*T_MONI, wait=2.6)
    R.tap(*T_START, wait=3.0)
    R.tap(*T_DEPLOY, wait=9.0)
    if verbose:
        print("[enter] 焦点 %s" % R.focus())


def leave(verbose=True):
    R.tap(*T_QUIT, wait=1.6)
    R.tap(*T_CONFIRM, wait=3.0)
    R.tap(64, 1360, wait=2.5)       # 修炼宝典 → 返回
    if verbose:
        print("[leave] 焦点 %s" % R.focus())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--enter", action="store_true")
    ap.add_argument("--act", action="store_true")
    ap.add_argument("--leave", action="store_true")
    ap.add_argument("--watch", type=float, default=0.0)
    ap.add_argument("--policy", default="range")
    ap.add_argument("--secs", type=float, default=60.0)
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--tag", default="battle")
    args = ap.parse_args()

    if args.watch:
        watch(args.watch)
        return
    if args.enter:
        enter()
        return
    if args.leave:
        leave()
        return
    fight(args.policy, args.secs, args.hz, args.tag)


if __name__ == "__main__":
    main()
