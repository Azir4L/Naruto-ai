"""离线估算「节奏闸门」会拦掉多少出招 —— 用现有日志，不碰设备。

## 为什么本脚本的第二版（now 模式）才是对的

第一版问的是「到下一个替身时刻，CD 好了几个」——但替身最多 15 秒后才来，
而 skill3 的 CD 只有 8 秒、秘卷 20 秒，于是几乎所有东西到那时都好了，
资源数恒定 → 「裸奔率」只有 0.1%，跑出来毫无信息量。

用户 m39197 说的是「**自身的现有资源**能处理对方下一波替身」，
即：**对方替身落地的那个瞬间，我手上此刻已经能按出来什么**。
所以判据必须用 `now`（当前时刻）而不是 `wave`（替身时刻）：
对方替身之后会立刻反打，我没有 8 秒等 CD。

## ★★ 更关键的发现：训练场日志不能用来评估节奏

`COOLDOWN_INF = {skill1 0.7, skill2 0.9, skill3 0.7, c1a 0.7, ...}`
—— 采集期为消除「同观测不同标签」一直开着无尽火力。
于是**训练场里 CD 是 0.7 秒，资源永远充足**，节奏问题在数据里根本不存在。

→ 本脚本跑训练场日志只作**反面参照**：它证明「现有数据无法评估节奏」，
   不能证明「现有策略的节奏没问题」。真要评估必须在 `--real-cd` 下采。

用法：
  py -u train/rhythm_gate_sim.py --glob ".cap/teach-1107-*.jsonl" --mode now
  py -u train/rhythm_gate_sim.py --glob ".cap/teach-subday*.jsonl" --mode now --need 2
"""
import argparse
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))

# 真实冷却表（与 runtime/autoplay.py 的 COOLDOWN 对齐）
CD_REAL = {"skill1": 12.0, "skill2": 10.0, "skill3": 8.0,
           "c1a": 12.0, "c1c2": 12.0, "c2a": 10.0, "c3c2": 8.0, "c3a": 8.0,
           "scroll": 20.0, "summon": 3.0, "sub": 15.0, "attack": 3.4}
# 无尽火力下的冷却（训练场采集期实际生效的那套）
CD_INF = {"skill1": 0.7, "skill2": 0.9, "skill3": 0.7,
          "c1a": 0.7, "c1c2": 0.8, "c2a": 0.8, "c3c2": 1.0, "c3a": 1.0,
          "scroll": 1.2, "summon": 3.0, "sub": 15.0, "attack": 3.4}
COSTLY = set(["skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a",
              "scroll", "summon"])
SUB_CD = 15.0
HZ = 10.0


def avail(t, last, cd, has_scroll, has_summon, orbs):
    """t 这一刻我手上还能按出来几个「应对手段」。"""
    n = 0
    for nm in ("skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a"):
        t0 = last.get(nm)
        if t0 is None or (t0 + cd[nm]) <= t:
            n += 1
    if has_scroll:
        n += 1
    if has_summon:
        n += 1
    t_sub = last.get("sub")
    if orbs is not None and orbs >= 1 and (t_sub is None or (t_sub + SUB_CD) <= t):
        n += 1
    return n


def run_file(path, need, cd, mode="now", sub_period=15.0):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    if not rows:
        return None

    last = {}
    has_scroll = True
    has_summon = True
    atk_n = naked = block = 0
    atk_dmg = block_dmg = 0.0
    res_hist = []
    for r in rows:
        t = float(r.get("t", 0)) / HZ
        nm = r.get("aname") or ""
        dmg = float(r.get("dmg") or 0.0)
        orbs = r.get("orbs")
        if mode == "wave":
            t_ref = (math.floor(t / sub_period) + 1) * sub_period
        else:
            t_ref = t

        if nm in COSTLY or nm == "attack":
            atk_n += 1
            atk_dmg += dmg
            before = avail(t_ref, last, cd, has_scroll, has_summon, orbs)
            res_hist.append(before)
            last2 = dict(last)
            last2[nm] = t
            sc = has_scroll and nm != "scroll"
            su = has_summon and nm != "summon"
            after = avail(t_ref, last2, cd, sc, su, orbs)
            if after < need:
                naked += 1
                if nm in COSTLY:
                    block += 1
                    block_dmg += dmg

        if nm in CD_REAL:
            last[nm] = t
        if nm == "scroll":
            has_scroll = False
        if nm == "summon":
            has_summon = False

    avg = (sum(res_hist) / float(len(res_hist))) if res_hist else 0.0
    return {"file": os.path.basename(path), "atk": atk_n, "dmg": atk_dmg,
            "naked": naked, "block": block, "block_dmg": block_dmg, "avg_res": avg}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/teach-1107-*.jsonl")
    ap.add_argument("--mode", default="now", choices=["now", "wave"])
    ap.add_argument("--sub-period", type=float, default=15.0)
    ap.add_argument("--need", type=int, default=2, help="安全线：对方替身将好时要留几个手段")
    ap.add_argument("--cd", default="real", choices=["real", "inf"],
                    help="real=真实 CD（实战）；inf=无尽火力（训练场采集期）")
    a = ap.parse_args()

    cd = CD_REAL if a.cd == "real" else CD_INF
    paths = sorted(glob.glob(a.glob))
    if not paths:
        print("没有文件：%s" % a.glob)
        return 1
    print("[sim] 文件 %d 个 / 判据=%s / CD=%s / 安全线 %d"
          % (len(paths), a.mode, a.cd, a.need))
    print()

    tot = {"atk": 0, "dmg": 0.0, "naked": 0, "block": 0, "block_dmg": 0.0}
    rows = []
    for p in paths:
        r = run_file(p, a.need, cd, a.mode, a.sub_period)
        if not r:
            continue
        rows.append(r)
        for k in tot:
            tot[k] += r[k]
    rows.sort(key=lambda x: -x["atk"])

    print("%-32s %6s %8s %8s %7s %7s %8s"
          % ("文件", "出招", "总伤害", "均资源", "裸奔", "被拦", "拦掉伤害"))
    print("-" * 84)
    for r in rows[:16]:
        print("%-32s %6d %8.2f %8.2f %6.1f%% %6.1f%% %8.3f"
              % (r["file"][:32], r["atk"], r["dmg"], r["avg_res"],
                 100.0 * r["naked"] / max(1, r["atk"]),
                 100.0 * r["block"] / max(1, r["atk"]), r["block_dmg"]))
    print("-" * 84)
    avg_all = (sum([r["avg_res"] * r["atk"] for r in rows]) / max(1, tot["atk"]))
    print("%-32s %6d %8.2f %8.2f %6.1f%% %6.1f%% %8.3f"
          % ("合计", tot["atk"], tot["dmg"], avg_all,
             100.0 * tot["naked"] / max(1, tot["atk"]),
             100.0 * tot["block"] / max(1, tot["atk"]), tot["block_dmg"]))
    print()
    print("[sim] 出手后资源 < %d 的比例 = %.1f%%（%d / %d）"
          % (a.need, 100.0 * tot["naked"] / max(1, tot["atk"]), tot["naked"], tot["atk"]))
    print("[sim] 闸门会拦掉 %.1f%% 的出招，拦掉的伤害占总量 %.1f%%"
          % (100.0 * tot["block"] / max(1, tot["atk"]),
             100.0 * tot["block_dmg"] / max(1e-9, tot["dmg"])))
    if a.cd == "inf":
        print()
        print("[sim] ★ 注意：这些日志采于**无尽火力**（CD 0.7~1.2s），")
        print("       资源恒充足 → 节奏问题在数据里不存在。此结果只能当反面参照，")
        print("       不能用来判断现有策略的节奏好坏。要评估必须 --real-cd 重采。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
