"""同一条时间轴上模拟三种策略，量化「唯伤害」与「守节奏」的差别。

## 为什么需要这个

`train/policy_compare.py` 只回答了「哪一招期望伤害高」。用户 m39164 指出那不是
评价策略的标准，因为**把资源交完换伤害，会在对方替身后变成挨打**。

本脚本把三种策略放在**同一份日志的历史时间轴**上重放（观测/距离/血量都照原日志，
只替换「这一拍选哪一招」），并且**按真实 CD 记账**，于是可以直接看：

    A 专家实际     —— 原日志做了什么
    B 唯伤害       —— 每拍在所有「够得着 + CD 好 + 点数够」的招里挑期望伤害最高的
    D 节奏感知     —— 同 B，但加闸门：出手后若可用手段 < need，就放弃这一招

三者比较四个量：
    · 总伤害
    · 出手后「可用手段 < need」的比例（裸奔率）—— 用户关心的核心指标
    · 每次对方替身落地那一刻「我还剩几个手段」的均值（越低越危险）
    · 有效伤害 = 伤害 × 风险系数（runtime/rhythm.py 的口径）

## 局限（必须写在结论里）

训练场木桩**不会替身**，所以「对方替身时刻」是**假设的**（默认 15s 周期）。
这决定了本脚本只能做**敏感性分析**，不能给出真值。要拿真值得去实战采
（训练教官模式），或者先读内存拿对方替身状态。

用法：
  py -u train/rhythm_policy_sim.py --glob ".cap/teach-1107-*.jsonl" --need 2 --sub-period 15
  py -u train/rhythm_policy_sim.py --glob ".cap/teach-*.jsonl" --need 2 --sub-period 12
"""
import argparse
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
sys.path.insert(0, HERE)

# 复用 policy_compare 里已经修好 bug 的射程表与动作→冷却映射
try:
    import policy_compare as PC
    REACH = dict(PC.REACH)
    ACT_CD = dict(PC.ACT_CD)
except Exception:
    REACH = {9: 2.88, 10: 6.62, 11: 3.30, 12: 4.14, 13: 2.00, 16: 1.20,
             17: 2.70, 18: 0.90, 19: 0.90, 20: 7.38, 21: 6.95}
    ACT_CD = {10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
              16: "scroll", 17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
ED = {}

CD_REAL = {"skill1": 12.0, "skill2": 10.0, "skill3": 8.0,
           "c1a": 12.0, "c1c2": 12.0, "c2a": 10.0, "c3c2": 8.0, "c3a": 8.0,
           "scroll": 20.0, "summon": 3.0, "sub": 15.0, "attack": 3.4}
# 无尽火力（训练场采集期实际生效的一套）：CD 被压到 0.7~1.2s
CD_INF = {"skill1": 0.7, "skill2": 0.9, "skill3": 0.7,
          "c1a": 0.7, "c1c2": 0.8, "c2a": 0.8, "c3c2": 1.0, "c3a": 1.0,
          "scroll": 1.2, "summon": 3.0, "sub": 15.0, "attack": 3.4}
CD = dict(CD_REAL)
HZ = 10.0
I_DIST = 19
DIST_NORM = 15.727


def build_ed(paths):
    """从日志统计每招的 E[D] = P(hit)·E[D|hit]，与 policy_compare 同口径。"""
    from collections import defaultdict
    hit_n = defaultdict(int)
    tot_n = defaultdict(int)
    hit_d = defaultdict(float)
    for p in paths:
        with open(p, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                nm = r.get("aname") or ""
                if nm not in NAME2IDX and nm != "attack":
                    continue
                tot_n[nm] += 1
                d = float(r.get("dmg") or 0.0)
                if r.get("hit") and d > 0:
                    hit_n[nm] += 1
                    hit_d[nm] += d
    ed = {}
    for nm, n in tot_n.items():
        if n < 3:
            continue
        ph = hit_n[nm] / float(n)
        e_hit = (hit_d[nm] / hit_n[nm]) if hit_n[nm] else 0.0
        ed[nm] = ph * e_hit
    return ed


def skill_pool():
    """可出招的槽位 → {名字: 动作号}。固定表，不依赖 ED（ED 是统计出来的）。"""
    return {nm: a for a, nm in ACT_CD.items()}


def pick_damage(dist, last, t, orbs):
    """唯伤害：在够得着 + CD 好 + 点数够的招里挑 E[D] 最大的。"""
    best = None
    for nm, a in NAME2IDX.items():
        r = REACH.get(a, 0.0)
        if r <= 0 or dist > r:
            continue
        if t - last.get(nm, -1e9) < CD.get(nm, 8.0):
            continue
        if nm == "sub" and (orbs is None or orbs < 1):
            continue
        e = ED.get(nm, 0.0)
        if best is None or e > best[0]:
            best = (e, a, nm)
    return best


def res_count(last, t, has_scroll, has_summon, orbs):
    n = 0
    for nm in ("skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a"):
        if t - last.get(nm, -1e9) >= CD[nm]:
            n += 1
    if has_scroll:
        n += 1
    if has_summon:
        n += 1
    if orbs is not None and orbs >= 1 and (t - last.get("sub", -1e9)) >= CD["sub"]:
        n += 1
    return n


def simulate(rows, need, sub_period, policy):
    """在历史时间轴上重放。policy: 'expert' | 'damage' | 'rhythm'"""
    last = {}
    has_scroll = True
    has_summon = True
    dmg_tot = naked = atk = 0
    val_tot = 0.0
    wave_res = []
    for r in rows:
        t = float(r.get("t", 0)) / HZ
        obs = r.get("obs34") or r.get("obs")
        orbs = r.get("orbs")
        dist = None
        if obs and len(obs) > I_DIST:
            dist = float(obs[I_DIST]) * DIST_NORM
        if dist is None:
            continue
        # 每到一个替身时刻，记「那一刻我剩几个手段」
        k = math.floor(t / sub_period)
        if k > len(wave_res):          # 首次跨过这个替身时刻
            wave_res.append(res_count(last, t, has_scroll, has_summon, orbs))

        nm_act = r.get("aname") or ""
        if policy == "expert":
            nm = nm_act
            a = None
            if nm not in CD:
                continue
            # ★ 专家也要过同一套 CD 闸门，否则「8702 次 vs 1200 次」不可比：
            #   原日志采于无尽火力（CD 0.7s），按真实 CD 重放时它会「作弊」。
            if t - last.get(nm, -1e9) < CD.get(nm, 8.0):
                continue
            hit = bool(r.get("hit"))
            dmg = float(r.get("dmg") or 0.0)
        else:
            best = pick_damage(dist, last, t, orbs)
            if best is None:
                continue
            _, a, nm = best
            hit = True                 # 用期望伤害代替实测
            dmg = float(ED.get(nm, 0.0))

        if nm not in ED and nm not in ("sub",):
            if nm.startswith("move") or nm == "still":
                continue
        # 节奏闸门：出手后资源不足就放弃
        if policy == "rhythm":
            last2 = dict(last)
            last2[nm] = t
            sc = has_scroll and nm != "scroll"
            su = has_summon and nm != "summon"
            if res_count(last2, t, sc, su, orbs) < need:
                continue

        atk += 1
        dmg_tot += dmg
        # 裸奔判定
        last2 = dict(last)
        last2[nm] = t
        sc = has_scroll and nm != "scroll"
        su = has_summon and nm != "summon"
        after = res_count(last2, t, sc, su, orbs)
        if after < need:
            naked += 1
        # 风险折算
        res_before = res_count(last, t, has_scroll, has_summon, orbs)
        sp = 1.0 if (k + 1) * sub_period - t < 3.0 else 0.3
        rf = 0.10 if res_before <= 0 else (0.40 if res_before == 1 else (0.75 if res_before == 2 else 1.0))
        rf *= (1.0 - 0.55 * sp)
        val_tot += dmg * max(0.05, rf)

        if nm in CD:
            last[nm] = t
        if nm == "scroll":
            has_scroll = False
        if nm == "summon":
            has_summon = False

    return {"atk": atk, "dmg": dmg_tot, "naked": naked, "val": val_tot,
            "wave_avg": (sum(wave_res) / len(wave_res)) if wave_res else 0.0,
            "waves": len(wave_res)}


NAME2IDX = {}


def main():
    global NAME2IDX
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/teach-1107-*.jsonl")
    ap.add_argument("--need", type=int, default=2)
    ap.add_argument("--sub-period", type=float, default=15.0)
    ap.add_argument("--cd", default="inf", choices=["inf", "real"],
                    help="inf=无尽火力(日志采集时的规则) real=真实CD(实战)")
    a = ap.parse_args()
    global CD
    CD = dict(CD_INF if a.cd == "inf" else CD_REAL)
    print("[sim] CD 规则 = %s" % ("无尽火力(0.7~1.2s)" if a.cd == "inf" else "真实(8~20s)"))

    NAME2IDX = skill_pool()
    if not NAME2IDX:
        print("可出招槽位为空")
        return 1
    global ED
    paths0 = sorted(glob.glob(a.glob))
    ED = build_ed(paths0)
    print("[sim] E[D] 表 %d 招：%s"
          % (len(ED), " ".join("%s=%.4f" % (k, v) for k, v in sorted(ED.items()))))
    print("[sim] 可出招槽位 %d 个：%s" % (len(NAME2IDX), ", ".join(sorted(NAME2IDX))))
    print("[sim] need=%d  sub_period=%.0fs" % (a.need, a.sub_period))
    print()

    paths = sorted(glob.glob(a.glob))
    rows_all = []
    for p in paths:
        with open(p, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows_all.append(json.loads(ln))
                except Exception:
                    pass
    print("[sim] 文件 %d 个 / 行 %d" % (len(paths), len(rows_all)))

    # 按文件逐个重放（每个文件的 t 都从 0 开始，混在一次会把 CD 判死）
    files_rows = []
    for p in paths:
        rs = []
        with open(p, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rs.append(json.loads(ln))
                except Exception:
                    pass
        if rs:
            files_rows.append(rs)

    out = {}
    for pol in ("expert", "damage", "rhythm"):
        agg = {"atk": 0, "dmg": 0.0, "naked": 0, "val": 0.0,
               "wave_avg": 0.0, "waves": 0}
        wsum = 0.0
        for rs in files_rows:
            r = simulate(rs, a.need, a.sub_period, pol)
            for k in ("atk", "dmg", "naked", "val", "waves"):
                agg[k] += r[k]
            wsum += r["wave_avg"] * r["waves"]
        agg["wave_avg"] = (wsum / agg["waves"]) if agg["waves"] else 0.0
        out[pol] = agg
        print("  %-8s 出招 %5d  %s %8.3f  裸奔 %5.1f%%  替身时均剩 %.2f 个  有效 %8.3f"
              % (pol, agg["atk"], "伤害", agg["dmg"],
                 100.0 * agg["naked"] / max(1, agg["atk"]), agg["wave_avg"], agg["val"]))
    print()
    e, d, h = out["expert"], out["damage"], out["rhythm"]
    print("[sim] 唯伤害相对专家：伤害 %+.1f%%  裸奔率 %+.1f pt  有效伤害 %+.1f%%"
          % (100.0 * (d["dmg"] / max(1e-9, e["dmg"]) - 1),
             100.0 * (d["naked"] / max(1, d["atk"]) - e["naked"] / max(1, e["atk"])),
             100.0 * (d["val"] / max(1e-9, e["val"]) - 1)))
    print("[sim] 节奏闸门相对唯伤害：伤害 %+.1f%%  裸奔率 %+.1f pt  有效伤害 %+.1f%%"
          % (100.0 * (h["dmg"] / max(1e-9, d["dmg"]) - 1),
             100.0 * (h["naked"] / max(1, h["atk"]) - d["naked"] / max(1, d["atk"])),
             100.0 * (h["val"] / max(1e-9, d["val"]) - 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
