"""采集日志的标签信息量体检。

**为什么需要这个脚本**

行为克隆（BC）的上限由标签的可预测性决定。如果采集器自己在按射程滚轮子选技能，
那么动作标签就是噪声 —— 用信息论量出来过一次：`H(action)=3.347 bit`、
`H(action|距离桶)=3.214 bit`，只有 0.133 bit 可解释，理论上限 acc ≈ 0.040，
实测 val_acc 0.290（模型其实是靠"多数类"在混）。

所以改完 `pick_skill` 之后，**唯一能证明改动有效**的判据不是 loss 也不是 val_acc，
而是 `H(action) − H(action|state)` 有没有从 0.133 bit 抬起来。

用法:
    py entropy_report.py .cap/teach-1104-213013-main3.jsonl
    py entropy_report.py .cap/teach-*.jsonl          # 多份对比
    py entropy_report.py <log> --drop-still          # 与 build_bc 同口径
    py entropy_report.py <log> --bins 8              # 距离桶数
"""

import argparse
import glob
import json
import math
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

# 移动/静止动作：它们由走位逻辑决定，与对手距离的关系和攻击动作不同，
# BC 训练时也默认丢弃（build_bc.py --drop-still）。
MOVE_ACTIONS = set(range(0, 9))          # 0-7 八向 + 8 still


def entropy(counter):
    """香农熵（bit）。"""
    n = sum(counter.values())
    if n <= 0:
        return 0.0
    h = 0.0
    for c in counter.values():
        p = c / n
        h -= p * math.log2(p)
    return h


def cond_entropy(table):
    """条件熵 H(Y|X)：table[x] 是 Counter(y)。"""
    n = sum(sum(c.values()) for c in table.values())
    if n <= 0:
        return 0.0
    h = 0.0
    for c in table.values():
        nx = sum(c.values())
        if nx <= 0:
            continue
        h += (nx / n) * entropy(c)
    return h


def load(path, drop_still=False, only_hit=False):
    """读 jsonl，返回 [(action, aname, dist, hit, dmg)]。"""
    rows = []
    bad = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                bad += 1
                continue
            a = r.get("action")
            if a is None:
                bad += 1
                continue
            if drop_still and a in MOVE_ACTIONS:
                continue
            if only_hit and not r.get("hit"):
                continue
            loc = r.get("loc") or {}
            d = loc.get("dist")
            if d is None or not r.get("pos_ok", True):
                # 坐标缺失的行在 BC 里也是 NaN 帧，统一跳过以免污染统计
                continue
            rows.append((int(a), r.get("aname") or str(a), float(d),
                         bool(r.get("hit")), float(r.get("dmg") or 0.0)))
    return rows, bad


def report(path, bins=8, drop_still=False, only_hit=False):
    rows, bad = load(path, drop_still=drop_still, only_hit=only_hit)
    name = os.path.basename(path)
    print("=" * 74)
    print("%s   n=%d  (坏行 %d)%s%s" % (
        name, len(rows), bad,
        "  [drop-still]" if drop_still else "",
        "  [only-hit]" if only_hit else ""))
    if not rows:
        print("  空，跳过")
        return None

    act = Counter(r[0] for r in rows)
    h_act = entropy(act)
    n_cls = len(act)
    base = max(act.values()) / len(rows)
    print("  动作种类 %d   H(action)=%.3f bit   多数类基线 acc=%.3f"
          % (n_cls, h_act, base))

    # 距离分桶
    ds = sorted(r[2] for r in rows)
    lo, hi = ds[0], ds[-1]
    span = max(1e-6, hi - lo)
    def bucket(d):
        return min(bins - 1, int((d - lo) / span * bins))

    tbl = defaultdict(Counter)
    for r in rows:
        tbl[bucket(r[2])][r[0]] += 1
    h_act_given_d = cond_entropy(tbl)
    mi_d = h_act - h_act_given_d
    print("  H(action|距离桶 %d)=%.3f bit   可解释信息量 MI=%.3f bit"
          % (bins, h_act_given_d, mi_d))

    # 距离 + 奥义点无关的其他状态维度：用 obs 前若干维离散化做联合分桶，
    # 看"整个状态"能解释多少（上限估计，bin 越细 MI 越大，仅供横向比较）。
    tbl2 = defaultdict(Counter)
    for r in rows:
        tbl2[bucket(r[2])][r[0]] += 1
    # 每桶最大类占比
    worst = []
    for b in sorted(tbl.keys()):
        c = tbl[b]
        n = sum(c.values())
        top = c.most_common(1)[0]
        worst.append((lo + span * (b + 0.5) / bins, n, top[0], top[1] / n))
    print("  分桶明细： 距离中心 / n / 最大类 / 占比")
    for d, n, a, p in worst:
        print("    %6.2f  %5d  %-8s %.2f" % (d, n, str(a), p))

    # 命中率：标签是否有物理意义
    hits = [r for r in rows if r[3]]
    if hits:
        by_a = defaultdict(lambda: [0, 0])
        for r in rows:
            by_a[r[1]][1] += 1
            if r[3]:
                by_a[r[1]][0] += 1
        print("  各动作命中率：")
        for a, (h, n) in sorted(by_a.items(), key=lambda kv: -kv[1][1]):
            print("    %-8s %4d/%4d  %.2f  dmg/次=%.5f"
                  % (a, h, n, h / n,
                     sum(r[4] for r in rows if r[1] == a) / max(1, n)))

    # 理论 acc 上限：在已知状态下猜多数类
    upper = 0.0
    for c in tbl.values():
        upper += max(c.values())
    upper /= len(rows)
    print("  距离桶内猜多数类的 acc 上限 = %.3f" % upper)
    return {"n": len(rows), "h": h_act, "h_cond": h_act_given_d,
            "mi": mi_d, "base": base, "upper": upper, "cls": n_cls}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--bins", type=int, default=8)
    ap.add_argument("--drop-still", action="store_true",
                    help="丢掉移动/静止动作（与 build_bc 同口径）")
    ap.add_argument("--only-hit", action="store_true",
                    help="只看命中帧（诊断用，不是训练口径）")
    a = ap.parse_args()

    paths = []
    for p in a.logs:
        g = glob.glob(p) if any(ch in p for ch in "*?[") else [p]
        paths.extend(g)
    if not paths:
        print("没有匹配的日志")
        return 2

    res = []
    for p in paths:
        r = report(p, bins=a.bins, drop_still=a.drop_still, only_hit=a.only_hit)
        if r:
            res.append((os.path.basename(p), r))

    if len(res) > 1:
        print("=" * 74)
        print("汇总（MI 越大越好；MI≈0 说明标签就是噪声，BC 学不到东西）")
        print("%-38s %6s %7s %7s %7s" % ("log", "n", "H", "MI", "上限"))
        for name, r in res:
            print("%-38s %6d %7.3f %7.3f %7.3f"
                  % (name[:38], r["n"], r["h"], r["mi"], r["upper"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
