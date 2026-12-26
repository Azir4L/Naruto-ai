# -*- coding: utf-8 -*-
"""dps_table —— 从采集日志生成「招式 × 距离带」的实测期望伤害表。

## 为什么需要它（2026-11-06）

`autoplay.DPS` 是手写常量（attack 0.0300 / scroll 0.0222 / c3a 0.0112 ...），
用来给 `pick_skill()` 排序。手写值的两个问题：

1. **它是全局平均，没有距离维度**。可实测下来同一招在不同距离带的期望伤害
   差 2~5 倍（`attack` 在 1.6-2.2 带 0.0111、在 0-1.0 带只有 0.0026）。
2. **它把 `skill1` 压死**。手写 DPS 表里 skill1 是 0.0028（排最后），于是
   采集器几乎从不选它（cd2 9 次 / cd3 6 次）。但全量日志实测 skill1 在
   5.2-7.0 带是 **0.0327**（该带最高）、在 0-1.0 带 0.0230 —— 它只是样本少，
   不是不好用。全局平均 + 收缩把这个真实信号抹平了。

## 口径

「每次尝试的期望伤害」= 该 (招式, 距离带) 的总伤害 / 尝试次数。
**分母用尝试次数而不是命中次数** —— 我们要回答的是「在这个距离放这一招，
平均能换来多少伤害」，打空也要计成本。

    E[dmg | skill, band] = sum(dmg) / n_attempts

对 n 很小的格子做贝叶斯收缩（向该招式的全局值收缩），避免「1 次命中 0.13
就以为它是神技」：

    shrunk = (n * obs + K * global_skill) / (n + K)

## 距离带

带边界必须与 `autoplay.Expert.bands` 一致才不会被「采集器自己挑的位置」
带偏。默认用 `(0,1.0,1.6,2.2,3.0,4.0,5.2,7.0,inf)` —— 比 `bands`
（0.6/1.2/2.0/3.0/4.2/5.5）更细，因为射程阈值（2.88 / 3.30 / 4.14 / 6.62
/ 6.95 / 7.38）都落在这些边界附近。

## 用法

    py dps_table.py                          # 扫 .cap/teach-*.jsonl，写 models/dps_table.json
    py dps_table.py --show                   # 只打印表格
    py dps_table.py --glob "../.cap/teach-1106-*.jsonl"

    import dps_table as DT
    v = DT.value("skill1", 1.3)              # 收缩后的期望伤害
    nm = DT.best(1.3, ["c3a","skill1"])      # 该距离带里最好的
"""
import argparse
import collections
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODELS = os.path.join(ROOT, "models")

# 与 autoplay.PRIORITY 的技能名一致（不含 move_*/still）
SKILLS = ["attack", "skill1", "skill2", "skill3",
          "c1a", "c1c2", "c2a", "c3c2", "c3a", "scroll",
          # ★ 2026-11-09：通灵(summon) 之前连 SKILLS 都没有 → rate() 恒 None
          #   → 四十万行语料里 summon 样本 0 条。实测它是真伤害技
          #   （_pr60 贴身 5/5，单发 0.0618~0.1061，均 0.0951）。
          "summon",
          # ★ 2026-11-08：补上奥义与长按派生平A。此前它们不在 SKILLS 里，
          #   于是 `rate()` 对它们永远返回 None，`autoplay.dps_of()` 只能退回
          #   手写 `DPS`/`DPS_PRIOR`，`models/dps_table.json` 里也完全查不到
          #   —— 换句话说，采集器这两周攒的 ult/c1La/c3La 样本一次都没进
          #   决策打分。实测样本量已经够（ult_a 52 / ult_b 32 / ult_c 13 /
          #   c1La 25 / c3La 36），再加 4 万行后会更稳。
          "ult_a", "ult_b", "ult_c", "c1La", "c3La"]

BANDS = [0.0, 1.0, 1.6, 2.2, 3.0, 4.0, 5.2, 7.0, 1e9]

SHRINK_K = 25.0        # 收缩强度：n=25 时实测与全局各占一半
MIN_N = 5              # 少于这么多尝试的格子直接退回全局值


def band_of(d):
    for i in range(len(BANDS) - 1):
        if BANDS[i] <= d < BANDS[i + 1]:
            return i
    return len(BANDS) - 2


def band_label(i):
    hi = BANDS[i + 1]
    if hi >= 1e8:
        return "%.1f+" % BANDS[i]
    return "%.1f-%.1f" % (BANDS[i], hi)


def scan(paths, reattr=True):
    """返回 {(skill, band): [n_attempt, n_hit, sum_dmg]}。

    reattr=True 时，对每份日志先在**内存里**跑一遍修正后的归属规则
    （见 `runtime/reattr.py`：attack 的 LAG_MIN=1 / LAG_MAX=34），
    用修好的 hit/dmg 建表。不落中间文件，不重复计数。
    """
    tab = collections.defaultdict(lambda: [0, 0, 0.0])
    nrows = 0
    nfiles = 0
    RA = None
    if reattr:
        try:
            import reattr as RA          # noqa: F811
        except Exception:                # noqa: BLE001
            RA = None
    for f in paths:
        nfiles += 1
        try:
            fh = open(f, encoding="utf-8")
        except OSError:
            continue
        rows = []
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        if RA is not None and rows:
            try:
                RA.reattribute(rows)
            except Exception:            # noqa: BLE001
                pass                     # 归因失败就退回原标签，不丢数据
        for r in rows:
            nrows += 1
            nm = r.get("aname") or ""
            if nm not in SKILLS:
                continue
            d = (r.get("loc") or {}).get("dist")
            if d is None:
                continue
            t = tab[(nm, band_of(d))]
            t[0] += 1
            if r.get("hit"):
                t[1] += 1
                t[2] += float(r.get("dmg") or 0.0)
    return tab, nrows, nfiles


def build(tab):
    """把原始计数转成收缩后的表。返回 dict 结构（可直接 json 落盘）。"""
    glob_skill = {}
    for nm in SKILLS:
        n = h = 0
        s = 0.0
        for bi in range(len(BANDS) - 1):
            t = tab.get((nm, bi))
            if t:
                n += t[0]
                h += t[1]
                s += t[2]
        glob_skill[nm] = {"n": n, "hit": h, "dmg": round(s, 6),
                          "per_attempt": round(s / n, 6) if n else None}

    # 全局兜底：所有招式一起的 per_attempt（给完全没样本的招式用）
    alln = sum(v["n"] for v in glob_skill.values())
    alld = sum(v["dmg"] for v in glob_skill.values())
    grand = (alld / alln) if alln else 0.0

    cells = {}
    for nm in SKILLS:
        g = glob_skill[nm]["per_attempt"]
        if g is None:
            g = grand
        for bi in range(len(BANDS) - 1):
            t = tab.get((nm, bi))
            if not t or t[0] < MIN_N:
                continue
            n = t[0]
            obs = t[2] / n
            shrunk = (n * obs + SHRINK_K * g) / (n + SHRINK_K)
            cells["%s|%d" % (nm, bi)] = {
                "skill": nm, "band": band_label(bi),
                "lo": BANDS[bi], "hi": BANDS[bi + 1],
                "n": n, "hit": t[1], "hitrate": round(t[1] / n, 4),
                "obs": round(obs, 6), "shrunk": round(shrunk, 6),
            }
    return {"bands": BANDS, "shrink_k": SHRINK_K, "min_n": MIN_N,
            "global": glob_skill, "grand": round(grand, 6), "cells": cells}


def save(tbl, path=None):
    path = path or os.path.join(MODELS, "dps_table.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tbl, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


_LOADED = {"tbl": None}


def reload(path=None):
    path = path or os.path.join(MODELS, "dps_table.json")
    _LOADED["tbl"] = None
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            _LOADED["tbl"] = json.load(f)
    except (OSError, ValueError):
        _LOADED["tbl"] = None
    return _LOADED["tbl"]


def value(nm, dist, default=None):
    """该距离带的**绝对**收缩期望伤害（伤害/次尝试）。"""
    tbl = _LOADED["tbl"]
    if tbl is None:
        tbl = reload()
    if not tbl:
        return default
    c = tbl["cells"].get("%s|%d" % (nm, band_of(dist)))
    if c:
        return c["shrunk"]
    g = (tbl.get("global") or {}).get(nm) or {}
    v = g.get("per_attempt")
    if v is None:
        v = tbl.get("grand")
    return default if v is None else v


REL_MIN = 0.40
REL_MAX = 2.50


def rel(nm, dist, default=1.0):
    """该距离带的**相对**强度：`band值 / 该招全局值`，裁剪到 [0.40, 2.50]。"""
    tbl = _LOADED["tbl"]
    if tbl is None:
        tbl = reload()
    if not tbl:
        return default
    c = tbl["cells"].get("%s|%d" % (nm, band_of(dist)))
    if not c:
        return default
    g = (tbl.get("global") or {}).get(nm) or {}
    base = g.get("per_attempt")
    if not base or base <= 0.0:
        return default
    r = c["shrunk"] / base
    return max(REL_MIN, min(REL_MAX, r))


# ══════════════════════════════════════════════════════════════════════
# ★★★ 单位时间收益（真正可跨招比较的口径，2026-11-06）
# ══════════════════════════════════════════════════════════════════════
# `per_attempt`（每次尝试的伤害）**不能跨招比**，因为「一次尝试」对不同招式
# 意味着不同的时间成本与不同的结算次数：
#
#   * `attack` 一轮是 **16 连按 3.2 s**，伤害分散在 32 拍里，而采集器的伤害
#     归属窗口只有 `LAG_MAX=13` 拍（1.3 s）→ 后面 20 拍的伤害**根本没记到
#     这条 attack 记录上**。日志实测 per_attempt 只有 0.0066，而
#     `attack_combo_test.py` 的血量真值是一轮 0.1018（15 倍差）。
#   * `scroll` 一次尝试就是一次完整结算。
#
# 所以统一换算成「**每秒伤害**」= per_attempt / 该招占用秒数。占用秒数取
# 「采集期无 CD 下从按下到能再按」的墙钟时间（近似技能动画时长）。
#
# 实测（全量 62 个 teach 日志 / 11871 攻击样本）：
#     skill3 0.0348/s  skill1 0.0329/s  c3a 0.0232/s  c1c2 0.0229/s
#     scroll 0.0222/s  c3c2 0.0187/s  c2a 0.0185/s  c1a 0.0172/s
#     skill2 0.0114/s
#
# ★ 这份排序和 `autoplay.DPS`（手写表）差得很远：手写表把 `skill1` 排最后
#   （0.0022），实测它排**第二**（0.0329）—— 因为手写值来自「CD 表小 20 倍、
#   按键被吞」那一批旧数据。这正是 `skill1` 在 cd2/cd3 里只被选 6~9 次的根因。
OCCUPY = {            # 秒：一次施放占用多少墙钟时间（≈ 动画时长，无尽火力下）
    "attack": 3.40,   # 16 连按 15×0.20 s + 收招；伤害归属受 LAG_MAX 截断
    "skill1": 0.70,
    "skill2": 0.90,
    "skill3": 0.70,
    "c1a": 0.70,
    "c1c2": 0.80,
    "c2a": 0.80,
    "c3c2": 1.00,
    "c3a": 1.00,
    "scroll": 1.20,
    # ★ 2026-11-09：通灵一次占用很短（召唤动画），真正瓶颈是 24.2 s 的 CD
    #   （_pr62 实测 HIT 间隔 24.2/24.2）。`dps_of()` 的 max(OCCUPY, cd_of)
    #   会自动抬到 CD 那档，所以这里取动画时长即可。
    "summon": 1.00,
    # ★ 2026-11-08：奥义与长按派生。
    #   奥义的真实瓶颈不是 CD（COOLDOWN 里写的 6/8/5 s）而是**4 点奥义点**：
    #   一次奥义吃满 4 点、每 3 s 回 1 点 → 实际间隔约 12 s，所以分母取 12 s。
    #   长按派生平A = 前置技能 + 900 ms 平A，动画本身约 2.0 s，
    #   但前置技能带 12 s / 8 s 冷却，`dps_of()` 的 max(OCCUPY, cd_of) 会
    #   自动抬到 CD 那档（与手写表 0.0095 = 0.114/12、0.0151 = 0.1206/8 一致）。
    "ult_a": 12.0,
    "ult_b": 12.0,
    "ult_c": 12.0,
    "c1La": 2.00,
    "c3La": 2.00,
}

# 日志里被系统性低估的招式：用血量真值覆盖 per_attempt。
# `attack` 一轮 16 连实测 0.1018（`runtime/attack_combo_test.py`：
#   单点 0.0080 / 2 连 0.0083 / 5 连 0.0181 / 8 连 0.0412 / 12 连 0.0605 / 16 连 0.1018）
# 日志里的 0.0066 是 LAG_MAX 截断后的残值，不能当真实收益。
RATE_OVERRIDE = {"attack": 0.1018}


def rate(nm, dist=None, default=None, occ=None):
    """每秒伤害（跨招可比的唯一口径）。

    有分档数据时用「该档收缩值 / OCCUPY」，否则用「全局 per_attempt / OCCUPY」。
    `RATE_OVERRIDE` 里的招式直接用覆盖值（它们的日志值被系统性低估）。

    ★ 2026-11-08：`occ` 参数允许调用方覆盖分母。
      默认的 `OCCUPY` 是**无尽火力下**的动画占用时间（skill1 0.70 s）。
      一旦关掉无尽火力（`autoplay.INF_FIRE = False`，即按真实 CD 采集），
      同一个技能要等 12 s，分母还是 0.70 就等于把它的收益放大 17 倍 ——
      实测后果：真 CD 那一批（`realcd1`）里 `skill1/skill3` 的 rate 是 attack
      的 1.7~2 倍，`pick_skill()` 于是永不选 attack（320 步里只有 6 次），
      而真实对局里平 A 才是主要伤害来源。调用方应传
      `occ = max(OCCUPY[nm], 真实CD[nm])`。
    """
    occ = occ if occ else OCCUPY.get(nm)
    if not occ:
        return default
    if nm in RATE_OVERRIDE:
        return RATE_OVERRIDE[nm] / occ
    tbl = _LOADED["tbl"]
    if tbl is None:
        tbl = reload()
    if not tbl:
        return default
    if dist is not None:
        c = tbl["cells"].get("%s|%d" % (nm, band_of(dist)))
        if c:
            return c["shrunk"] / occ
    g = (tbl.get("global") or {}).get(nm) or {}
    v = g.get("per_attempt")
    if v is None:
        return default
    return v / occ


def rate_table(dist=None):
    """{skill: 每秒伤害}，用于打印与对比。"""
    out = {}
    for nm in SKILLS:
        v = rate(nm, dist)
        if v is not None:
            out[nm] = round(v, 5)
    return out


def best(dist, names):
    """给定距离和候选招式名，返回 (最好的名字, 值)；都没数据返回 (None, None)。"""
    bv = None
    bn = None
    for nm in names:
        v = value(nm, dist)
        if v is None:
            continue
        if bv is None or v > bv:
            bv, bn = v, nm
    return bn, bv


def show(tbl):
    print("%-8s" % "skill" + "".join("%14s" % band_label(i)
                                     for i in range(len(BANDS) - 1)))
    for nm in SKILLS:
        line = "%-8s" % nm
        for bi in range(len(BANDS) - 1):
            c = tbl["cells"].get("%s|%d" % (nm, bi))
            line += "%14s" % ("-" if not c else "%.4f/%d" % (c["shrunk"], c["n"]))
        print(line)
    print()
    print("=== 每个距离带的实测最优招（收缩值 / 原始值 / 样本数）===")
    for bi in range(len(BANDS) - 1):
        rows = [tbl["cells"]["%s|%d" % (nm, bi)] for nm in SKILLS
                if "%s|%d" % (nm, bi) in tbl["cells"]]
        if not rows:
            print("%-10s 无样本" % band_label(bi))
            continue
        rows.sort(key=lambda r: -r["shrunk"])
        r = rows[0]
        print("%-10s %-8s %.4f  (原始 %.4f  命中率 %.2f  n=%d)" % (
            band_label(bi), r["skill"], r["shrunk"], r["obs"], r["hitrate"], r["n"]))
    print()
    print("%-8s %8s %8s %10s" % ("skill", "n", "hitrate", "per_attempt"))
    for nm in SKILLS:
        g = tbl["global"][nm]
        pa = "%.4f" % g["per_attempt"] if g["per_attempt"] is not None else "-"
        hr = "%.2f" % (g["hit"] / g["n"]) if g["n"] else "-"
        print("%-8s %8d %8s %10s" % (nm, g["n"], hr, pa))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=os.path.join(ROOT, ".cap", "teach-*.jsonl"),
                    help="teach 日志 glob（默认全部历史）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--show", action="store_true", help="只打印，不写盘")
    ap.add_argument("--dry-run", action="store_true", help="统计但不写盘")
    # ★ 2026-11-07：**默认就对全量语料套用修正后的归因规则**。
    #   踩过的坑：为了修 attack 的标签，我先用 `reattr.py` 生成了 8 个
    #   `*-reattr.jsonl`，然后就拿这 8 个文件重建了 models/dps_table.json。
    #   那 8 个文件只覆盖 1107 当天的 30,787 行，占全量语料（72 文件/25 万行）
    #   的 12% —— 结果表里只剩 6 个招式有数据，`attack` 直接消失，
    #   下一批采集动作种类从 10 塌到 6。**修归因不等于可以缩小语料。**
    #   现在的做法：扫全部 `teach-*.jsonl`（排除 `-reattr` 副本，避免重复计数），
    #   在内存里对每份日志跑一遍 `reattr.reattribute()`，再用修正后的
    #   hit/dmg 建表。基线表备份在 `models/dps_table.before_reattr.json`。
    ap.add_argument("--no-reattr", action="store_true",
                    help="不套用修正归因（建基线表用，对比时才需要）")
    a = ap.parse_args()

    paths = sorted(glob.glob(a.glob))
    # 排除 -reattr.jsonl 副本：它们和原文件是同一批数据，一起扫会双计
    paths = [p for p in paths if not p.endswith("-reattr.jsonl")]
    if not paths:
        print("!! 没有匹配文件: %s" % a.glob)
        return 2
    tab, nrows, nfiles = scan(paths, reattr=(not a.no_reattr))
    tbl = build(tab)
    print("[dps] 扫 %d 个文件 / %d 行；有效格子 %d 个" % (
        nfiles, nrows, len(tbl["cells"])))
    show(tbl)
    if not a.show and not a.dry_run:
        p = save(tbl, a.out)
        print("\n[save] %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
