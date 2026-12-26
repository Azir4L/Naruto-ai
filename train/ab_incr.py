"""逐批增量受控实验：在同一验证集下，逐步并入候选批次，看平衡 acc 怎么动。

背景（为什么不能用单批 MI 当判据）：实测从合并池随机抽 n=163 的子集，MI 平均
0.759±0.083；抽 n=1273 只有 0.541±0.024。**小样本的 MI 天然偏高**，所以
「单批 MI 0.63 vs 合并 0.505」根本不是污染证据，只是统计偏差。

唯一可信的判据是**同一验证集下的受控 A/B**：验证集固定不动，只改训练集
内容，看 val_ce / 平衡 acc 的差值。本脚本把这件事自动化。

用法：
  py ab_incr.py --npz ../data/bc_all_g_obs34.npz --cand day13,subday,day12 --epochs 120
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ab_dirty import fit  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--base-exclude", default="day11,day9",
                    help="基线训练集里要排除的批次子串")
    ap.add_argument("--cand", default="day13,subday,day12",
                    help="逐个测试是否值得并入的候批（逗号分隔）")
    ap.add_argument("--val-split", type=float, default=0.20)
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    files = np.array([str(x).split("#")[0] for x in G])

    excl = [p for p in a.base_exclude.split(",") if p]
    cands = [p for p in a.cand.split(",") if p]
    # ★ 基线必须同时排除「脏批次」和「候选批次」，否则候选本来就在基线里，
    #   并集运算得不到任何增量（第一版就是这样，四个候选全是 +0 样本）。
    excl_all = excl + cands
    base_mask = ~np.array([any(p in f for p in excl_all) for f in files])
    cand_mask = {c: np.array([c in f for f in files]) for c in cands}

    # 验证集只从基线可用的分组里抽，之后所有实验共用它
    uniq = np.array(sorted(set(G[base_mask].tolist())))
    rng = np.random.RandomState(a.seed)
    rng.shuffle(uniq)
    n_val = max(1, int(round(len(uniq) * a.val_split)))
    val_g = set(uniq[:n_val].tolist())
    va = np.array([i for i, g in enumerate(G) if g in val_g], dtype=np.int64)

    def train_on(mask):
        tr = np.array([i for i in range(len(G)) if i not in set(va.tolist()) and mask[i]],
                      dtype=np.int64)
        ce, top1, bal, classes, rec = fit(S, A, tr, va, a.epochs, a.seed,
                                          a.hidden, a.lr, a.batch)
        return len(tr), ce, top1, bal

    print("[incr] 验证集 %d 组 / %d 样本（全程固定）" % (len(val_g), len(va)))
    n0, ce0, t0, b0 = train_on(base_mask)
    print("\n[incr] 基线（排除 %s）  train=%d  val_ce=%.4f  top1=%.4f  平衡acc=%.4f"
          % (a.base_exclude, n0, ce0, t0, b0))

    results = []
    for c in cands:
        if cand_mask[c].sum() == 0:
            print("[incr] %-10s 数据里没有，跳过" % c)
            continue
        n1, ce1, t1, b1 = train_on(base_mask | cand_mask[c])
        d = b1 - b0
        results.append((c, d, ce1 - ce0))
        print("[incr] +%-9s  train=%d(+%d)  val_ce=%.4f(%+.4f)  top1=%.4f(%+.4f)  平衡acc=%.4f(%+.4f)  %s"
              % (c, n1, n1 - n0, ce1, ce1 - ce0, t1, t1 - t0, b1, d,
                 "★值得并入" if d > 0.01 else ("有害" if d < -0.01 else "无显著影响")))

    # 一次性全并入
    allm = base_mask.copy()
    for c in cands:
        allm |= cand_mask[c]
    n2, ce2, t2, b2 = train_on(allm)
    print("\n[incr] 全部并入  train=%d(+%d)  val_ce=%.4f(%+.4f)  top1=%.4f  平衡acc=%.4f(%+.4f)"
          % (n2, n2 - n0, ce2, ce2 - ce0, t2, b2, b2 - b0))

    if results:
        best = max(results, key=lambda x: x[1])
        print("\n[incr] 单项最优：+%s（平衡acc %+.4f）" % (best[0], best[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
