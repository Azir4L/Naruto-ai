"""用「命中率半峰法」从历史采集日志反标定每个动作的**真实有效射程**。

## 为什么需要它

`models/range_cal.json` 里的射程来自更早的定点击杀实验（`dash_hit_window.py`），
那只测了「面向敌人、贴脸、放一发」的理想情况。真实采集里 `pick_skill()` 用
`reach_of()` = 标称 + 冲刺 判断「够不够得着」，但实测命中率曲线完全不是
`射程内 100% / 射程外 0%` 的形状，而是**从近到远缓慢衰减**，而且衰减点比
`reach_of()` 说的近得多。

## 判据

对每个动作，按决策时刻的 `loc.dist` 分桶统计命中率，然后：

    peak   = 各桶命中率的最大值
    valid  = 最后一个「命中率 >= peak * RATIO」的桶上界

用半峰而不是「峰值桶」是因为采集里近身样本多、远处样本少，峰值桶可能是
噪声（比如 3 个样本里 2 个命中）。半峰法对样本量更鲁棒。

## 为什么要用 dist 而不是别的

`loc.dist` 是**决策那一拍**的地面距离。对冲刺型技能（skill1/skill3/c3a/c3c2）
命中判定发生在冲刺途中，所以决策距离 3.0 命中 ≈ 冲刺后 3.0-4.82 的扫掠带。
这条曲线已经把冲刺算进去了 —— 这正是我们要的「实际能不能打到」。

用法:
    py range_halfpeak.py                 # 扫全部 teach-*.jsonl
    py range_halfpeak.py --glob "1107*"  # 只扫某批
    py range_halfpeak.py --json          # 输出可直接合并的 json
    py range_halfpeak.py --apply         # 写回 models/range_cal.json
"""
import argparse
import collections
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAP = os.path.join(ROOT, ".cap")
CAL = os.path.join(ROOT, "models", "range_cal.json")

# 桶边界（地面身位）。最后一个是「超过 7.0」的兜底桶。
BOUNDS = (0.6, 1.0, 1.4, 2.0, 2.6, 3.2, 4.0, 5.0, 7.0, 99.0)

# 半峰比例。0.5 = 传统半峰；这里放 0.45 是因为采集样本在远端很稀（每桶 3~8 个），
# 严格 0.5 会把「本来能用但样本少」的射程砍太狠。
RATIO = 0.45

# 每桶最少样本数，低于它不参与「有效射程」判定（但命中率照算、照打表）。
MIN_N = 4


def load_rows(pattern):
    files = sorted(glob.glob(os.path.join(CAP, "teach-%s.jsonl" % pattern)))
    rows = []
    for p in files:
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                a = r.get("action", 8)
                if not (9 <= a <= 21):
                    continue
                loc = r.get("loc") or {}
                d = loc.get("dist")
                if d is None:
                    continue
                r["_d"] = float(d)
                rows.append(r)
    return files, rows


def bucket_of(d):
    for b in BOUNDS:
        if d < b:
            return b
    return BOUNDS[-1]


def table(rows):
    """-> {aname: {bucket: [n, hit]}}"""
    tab = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
    for r in rows:
        cell = tab[r["aname"]][bucket_of(r["_d"])]
        cell[0] += 1
        if r.get("hit"):
            cell[1] += 1
    return tab


def half_peak(cells):
    """-> (peak_rate, valid_range, n_total, hits_total)

    ★ 用**累积**命中率而不是逐桶命中率。

    逐桶版本实测不可用：`c3c2` 峰值 52%、但 0.6 桶只有 22%（贴脸时角色会冲过头，
    确实容易空），于是「第一个跌破阈值就停」直接判成射程 0。而 `attack`/`c3c2`
    这类近身招**整条曲线是 U 形**（近身差、中距好、远距差），逐桶法对 U 形完全失效。

    累积口径回答的是真正要决策的那个问题：**「站在 R 身位，这一招放出去
    命中的概率是多少」** —— 也就是 hits(dist<=R)/n(dist<=R)。它对样本稀疏的远端
    桶不敏感，也不会被单桶噪声带偏。
    """
    n_all = sum(c[0] for c in cells.values())
    h_all = sum(c[1] for c in cells.values())
    if n_all == 0:
        return 0.0, 0.0, 0, 0

    # 累积表：cum[b] = (n_<=b, hits_<=b)
    cum = {}
    cn = ch = 0
    for b in BOUNDS:
        n, h = cells.get(b, [0, 0])
        cn += n
        ch += h
        cum[b] = (cn, ch)

    rates = [(b, cum[b][1] / cum[b][0]) for b in BOUNDS if cum[b][0] >= MIN_N]
    if not rates:
        return h_all / n_all, BOUNDS[-1], n_all, h_all

    peak = max(r for _, r in rates)
    thr = peak * RATIO

    # 最后一个「累积命中率仍 >= 阈值」的桶上界。
    # 不做「跌破即停」—— 远端的偶然回升（比如 7.0 桶只剩 6 个样本）会把它拉回来，
    # 所以只在**样本数足够**的桶里取最大值。
    valid = 0.0
    for b, r in rates:
        if r >= thr:
            valid = max(valid, b)
    return peak, valid, n_all, h_all


def main():
    global RATIO, MIN_N
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="*", help="文件名通配（不含 teach- 前缀与 .jsonl）")
    ap.add_argument("--ratio", type=float, default=RATIO)
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--json", action="store_true", help="只输出可合并的 json")
    ap.add_argument("--apply", action="store_true", help="写回 models/range_cal.json")
    a = ap.parse_args()

    RATIO, MIN_N = a.ratio, a.min_n

    files, rows = load_rows(a.glob)
    if not rows:
        print("[halfpeak] 没有攻击样本（检查 --glob 与 .cap 目录）")
        return 2

    print("[halfpeak] 文件 %d 个 / 攻击样本 %d" % (len(files), len(rows)))
    tab = table(rows)

    out = {}
    print()
    print("%-10s %6s %6s %8s %8s  %s" % ("动作", "样本", "命中", "峰值率", "有效射程", "逐桶命中率"))
    for nm in sorted(tab):
        cells = tab[nm]
        peak, valid, n_all, h_all = half_peak(cells)
        bars = []
        for b in BOUNDS:
            n, h = cells.get(b, [0, 0])
            bars.append("%s:%d%%/%d" % (b, (100 * h // n) if n else 0, n))
        out[nm] = {"peak": round(peak, 4), "range": round(valid, 2),
                   "n": n_all, "hit": h_all}
        print("%-10s %6d %6d %7.0f%% %8.2f  %s"
              % (nm, n_all, h_all, 100 * peak, valid, " ".join(bars)))

    if a.json or a.apply:
        print(json.dumps(out, ensure_ascii=False, indent=1))

    if a.apply:
        cur = {}
        if os.path.exists(CAL):
            with open(CAL, encoding="utf-8") as f:
                cur = json.load(f)
        changed = []
        for nm, rec in out.items():
            if rec["n"] < 20:
                continue          # 样本太少不动既有标定
            old = None
            ent = cur.get(nm)
            if isinstance(ent, dict):
                old = ent.get("range") or ent.get("max_hit")
            new = rec["range"]
            if old is None or abs(float(old) - new) > 0.15:
                changed.append((nm, old, new))
                cur[nm] = {"range": new, "peak": rec["peak"], "n": rec["n"],
                           "src": "halfpeak"}
        with open(CAL, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=1)
        print("\n[halfpeak] 写回 %s，改动 %d 项:" % (CAL, len(changed)))
        for nm, old, new in changed:
            print("   %-10s %s -> %.2f" % (nm, old, new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
