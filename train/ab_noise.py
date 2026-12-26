"""噪声底测量：同一份数据、同一超参，只换 seed，平衡 acc 抖多少。

★ 为什么必须先测这个：项目里所有「加某批有害 / 有益」的结论都是单次运行
  得出的。如果跨 seed 抖动本身就有 ±0.05，那任何小于它的差值都是噪声。
  之前已经踩过一次同类坑：train_bc_num 早期没设 seed，同一份 npz 连跑三次
  val_acc 是 0.641 / 0.700 / 0.679（抖 0.059）。

用法：
  py ab_noise.py --npz ../data/bc_all_g_obs34.npz --seeds 0,1,2,3,4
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
    ap.add_argument("--exclude", default="day11,day9",
                    help="训练集排除的批次子串（固定，只变 seed）")
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--val-split", type=float, default=0.20)
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    files = np.array([str(x).split("#")[0] for x in G])

    excl = [p for p in a.exclude.split(",") if p]
    keep = ~np.array([any(p in f for p in excl) for f in files])

    # 验证集固定（seed 0 抽一次），之后只变训练 seed
    uniq = np.array(sorted(set(G[keep].tolist())))
    rng = np.random.RandomState(0)
    rng.shuffle(uniq)
    n_val = max(1, int(round(len(uniq) * a.val_split)))
    val_g = set(uniq[:n_val].tolist())
    va = np.array([i for i, g in enumerate(G) if g in val_g], dtype=np.int64)
    tr = np.array([i for i, g in enumerate(G) if g not in val_g and keep[i]], dtype=np.int64)

    seeds = [int(x) for x in a.seeds.split(",") if x]
    print("[noise] 验证集 %d 组 / %d 样本；train %d 样本；seed %s"
          % (len(val_g), len(va), len(tr), seeds))

    rows = []
    for sd in seeds:
        ce, top1, bal, _, _ = fit(S, A, tr, va, a.epochs, sd, a.hidden, a.lr, a.batch)
        rows.append((sd, ce, top1, bal))
        print("[noise] seed=%d  val_ce=%.4f  top1=%.4f  平衡acc=%.4f" % (sd, ce, top1, bal))

    ce = np.array([r[1] for r in rows])
    t1 = np.array([r[2] for r in rows])
    bl = np.array([r[3] for r in rows])
    print("\n[noise] val_ce   mean %.4f  std %.4f  range %.4f"
          % (ce.mean(), ce.std(ddof=1) if len(ce) > 1 else 0, ce.max() - ce.min()))
    print("[noise] top1     mean %.4f  std %.4f  range %.4f"
          % (t1.mean(), t1.std(ddof=1) if len(t1) > 1 else 0, t1.max() - t1.min()))
    print("[noise] 平衡acc  mean %.4f  std %.4f  range %.4f"
          % (bl.mean(), bl.std(ddof=1) if len(bl) > 1 else 0, bl.max() - bl.min()))
    if len(bl) > 1:
        sd_bal = bl.std(ddof=1)
        print("\n[noise] ★ 判据：差值必须超过 2σ = %.4f 才算真信号"
              % (2 * sd_bal))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
