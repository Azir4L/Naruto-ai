"""多种子受控 A/B：每个条件跑 N 个 seed，报告均值 ± 标准差。

★ 为什么必须这样做：实测同一份数据、同超参，仅换 seed，平衡 acc 的
  std = 0.0230（n=5），range 0.0525。也就是说**单次运行的 -0.02~+0.02
  完全是噪声**。项目里此前所有「这批有害 / 那批有用」都是单跑结论。

判据（本脚本自动判定）：
  Δ > 2·σ_pooled                  → 真信号
  |Δ| <= 2·σ_pooled               → 落在噪声内，判「无法区分」
  两者样本量差异大时用 pooledσ，避免把「训练集更大所以更稳」误读成效应。

用法：
  py ab_multi.py --npz ../data/bc_all_g_obs34.npz \
      --cond "excl:day11,day9" --cond "excl:day11,day9,day13" --seeds 0,1,2,3,4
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
    ap.add_argument("--cond", action="append", default=[],
                    help="条件，格式 excl:子串,子串 （可重复给多个）")
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--val-split", type=float, default=0.20)
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()

    if not a.cond:
        print("[multi] 至少给一个 --cond")
        return 2

    z = np.load(a.npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    files = np.array([str(x).split("#")[0] for x in G])

    # 验证集从「所有条件都保留」的交集分组里抽 —— 保证各条件用的是同一批样本
    all_excl = set()
    parsed = []
    for c in a.cond:
        if not c.startswith("excl:"):
            print("[multi] 条件格式错误（要 excl:...）：%s" % c)
            return 2
        pats = [p for p in c[5:].split(",") if p]
        parsed.append((c, pats))
        all_excl.update(pats)
    common = ~np.array([any(p in f for p in all_excl) for f in files])
    uniq = np.array(sorted(set(G[common].tolist())))
    if len(uniq) < 4:
        print("[multi] 交集分组只有 %d 个，验证集无从抽取" % len(uniq))
        return 2
    rng = np.random.RandomState(0)
    rng.shuffle(uniq)
    n_val = max(1, int(round(len(uniq) * a.val_split)))
    val_g = set(uniq[:n_val].tolist())
    va = np.array([i for i, g in enumerate(G) if g in val_g], dtype=np.int64)
    print("[multi] 验证集 %d 组 / %d 样本（各条件共用）；种子 %s"
          % (len(val_g), len(va), a.seeds))
    seeds = [int(x) for x in a.seeds.split(",") if x]

    rows = []
    for name, pats in parsed:
        keep = ~np.array([any(p in f for p in pats) for f in files])
        tr = np.array([i for i, g in enumerate(G) if g not in val_g and keep[i]],
                      dtype=np.int64)
        bals, ces, t1s = [], [], []
        for sd in seeds:
            ce, top1, bal, _, _ = fit(S, A, tr, va, a.epochs, sd,
                                      a.hidden, a.lr, a.batch)
            ces.append(ce)
            t1s.append(top1)
            bals.append(bal)
        rows.append((name, len(tr), np.array(ces), np.array(t1s), np.array(bals)))
        print("\n[multi] %-28s train=%d" % (name, len(tr)))
        print("        val_ce   %.4f ± %.4f" % (np.mean(ces), np.std(ces, ddof=1) if len(ces) > 1 else 0))
        print("        top1     %.4f ± %.4f" % (np.mean(t1s), np.std(t1s, ddof=1) if len(t1s) > 1 else 0))
        print("        平衡acc  %.4f ± %.4f   (逐 seed %s)"
              % (np.mean(bals), np.std(bals, ddof=1) if len(bals) > 1 else 0,
                 np.round(bals, 3).tolist()))

    if len(rows) >= 2:
        base = rows[0]
        print("\n[multi] === 相对「%s」的差值（多 seed 均值）===" % base[0])
        for r in rows[1:]:
            d = np.mean(r[4]) - np.mean(base[4])
            s1 = np.std(base[4], ddof=1) if len(base[4]) > 1 else 0.0
            s2 = np.std(r[4], ddof=1) if len(r[4]) > 1 else 0.0
            pooled = float(np.sqrt((s1 ** 2 + s2 ** 2) / 2.0))
            verdict = ("真信号（%+.3f > 2σ=%.3f）" % (d, 2 * pooled)
                       if abs(d) > 2 * pooled
                       else "落在噪声内（|%+.3f| <= 2σ=%.3f），无法区分" % (d, 2 * pooled))
            print("  %-28s 平衡acc %+.4f   %s" % (r[0], d, verdict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
