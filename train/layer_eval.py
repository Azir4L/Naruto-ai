# -*- coding: utf-8 -*-
"""分层评估：按「到训练集的最近邻距离」分档，逐档比较 模型 vs kNN vs 多数类。

## 为什么要分层

`dup_audit.py` 实测：kNN(k=1) 的整体一致率 0.6984 是**两个群体加权**出来的

```
47.7% 的验证样本能找到距离 <0.01 的近邻  →  一致率 0.9968
52.3% 的样本最近邻 >0.01（真泛化）        →  一致率 0.4261
加权：0.477×0.9968 + 0.523×0.4261 = 0.6984
```

所以「模型 0.564 vs kNN 0.542 → 撞天花板」这个结论**不成立**：
整体数字掩盖了「近邻区模型是否也做到了 0.997」这个关键问题。

## 三种可能

| 观察 | 结论 |
|---|---|
| 模型在近邻档也接近 0.99 | 表示够用，瓶颈在离群样本 → 需要更多样化的采集 |
| 模型在近邻档明显低于 kNN | 模型欠拟合 → 加容量/训练更久，不是数据问题 |
| 模型在离群档高于 kNN | 模型有泛化优势 → 可以靠模型而非检索 |

## 输出

每档（最近邻距离）三行：`model / kNN / major` 的 top1 与平衡 acc，以及各档样本占比。

```bash
py train/layer_eval.py --npz data/bc_all_g_obs34.npz --ckpt ckpt/bc_file_obs34.pt
```
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BINS = [(0.0, 0.01), (0.01, 0.05), (0.05, 0.2), (0.2, 0.5), (0.5, 1.0), (1.0, 1e9)]
BIN_LABEL = ["<0.01", "0.01-0.05", "0.05-0.2", "0.2-0.5", "0.5-1.0", ">1.0"]


def macro_recall(y, p, K):
    rs = []
    for k in range(K):
        m = y == k
        if m.sum() == 0:
            continue
        rs.append(float((p[m] == k).mean()))
    return float(np.mean(rs)) if rs else 0.0


def load_net(path, in_dim=0, hidden=128):
    """复用 `eval_bc.load_net` —— 别在这里重写一遍。

    首版我按 `trunk.0.weight` 手搓了个 `nn.Sequential`，结果 key 全对不上
    （真实结构是 `trunk.*` + `pi.*` + `v.*` 的 PolicyNet）。与其维护第二份
    加载逻辑，不如直接调评估脚本里那份已经修过 bug 的版本。
    """
    import eval_bc as E
    return E.load_net(path, hidden, in_dim)


def preds_of(net, S):
    import eval_bc as E
    return E.preds_model(net, S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--split-key", default="file", choices=["group", "file"])
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--train-split", action="store_true",
                    help="复用 train_bc_num.split_by_group，与训练/评估同一份 val")
    a = ap.parse_args()

    import torch

    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    G = np.asarray([str(x) for x in z["groups"]])
    if a.split_key == "file":
        G = np.asarray([g.split("#")[0] for g in G])

    uniq = sorted(set(G.tolist()))
    if a.train_split:
        # ★ 2026-11-10：复用训练侧切分（协议第 1 条），key 用原始 groups
        _Graw = np.asarray([str(x) for x in z["groups"]])
        from train_bc_num import split_by_group as _sbg
        _tr, _va = _sbg(_Graw, a.holdout, seed=a.seed, key=a.split_key)
        m_va = np.zeros(len(_Graw), dtype=bool)
        m_va[np.asarray(_va, dtype=int)] = True
        print("[layer] 与 train_bc_num 同切分（key=%s, val_split=%.2f, seed=%d）"
              % (a.split_key, a.holdout, a.seed))
    else:
        rng = np.random.RandomState(a.seed)
        n_va = max(1, int(round(len(uniq) * a.holdout)))
        va = set(uniq[i] for i in rng.permutation(len(uniq))[:n_va])
        m_va = np.isin(G, list(va))
    Xtr, ytr = S[~m_va], A[~m_va]
    Xva, yva = S[m_va], A[m_va]
    K = int(max(A.max(), 0)) + 1
    print("[layer] %s：train %d / val %d ；%d 类；切分 %s"
          % (os.path.basename(a.npz), len(ytr), len(yva), K, a.split_key))

    # ---------------------------------------------------------- 最近邻距离
    mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-6
    Atr = (Xtr - mu) / sd
    Ava = (Xva - mu) / sd
    d = (Ava * Ava).sum(1)[:, None] - 2.0 * (Ava @ Atr.T) + (Atr * Atr).sum(1)[None, :]
    nn = np.argmin(d, axis=1)
    dmin = d[np.arange(len(nn)), nn]
    knn_pred = ytr[nn]

    # ---------------------------------------------------------- 模型
    net = load_net(a.ckpt, in_dim=S.shape[1])
    m_pred = preds_of(net, Xva)
    tr_pred = preds_of(net, Xtr)
    tr_acc = float((tr_pred == ytr).mean())
    print("[layer] ckpt 输入 %d 维 ；**训练集 top1 %.4f**" % (S.shape[1], tr_acc))
    if tr_acc < 0.90:
        print("[layer] ⚠ 训练集都只有 %.4f → 这是欠拟合（模型没记住训练数据），"
              "不是过拟合、也不是表示不足" % tr_acc)

    major = int(np.bincount(ytr, minlength=K).argmax())
    maj_pred = np.full(len(yva), major, dtype=np.int64)

    print("\n%-12s %6s %7s   %-18s %-18s %-18s"
          % ("最近邻距离", "样本", "占比", "model top1/平衡acc", "kNN top1/平衡acc", "major top1/平衡acc"))
    print("-" * 104)
    acc_model_all, acc_knn_all = [], []
    for (lo, hi), lab in zip(BINS, BIN_LABEL):
        m = (dmin >= lo) & (dmin < hi)
        n = int(m.sum())
        if n == 0:
            continue
        am = float((m_pred[m] == yva[m]).mean())
        ak = float((knn_pred[m] == yva[m]).mean())
        aj = float((maj_pred[m] == yva[m]).mean())
        bm = macro_recall(yva[m], m_pred[m], K)
        bk = macro_recall(yva[m], knn_pred[m], K)
        bj = macro_recall(yva[m], maj_pred[m], K)
        acc_model_all.append(am)
        acc_knn_all.append(ak)
        print("%-12s %6d %6.1f%%   %.4f / %.4f     %.4f / %.4f     %.4f / %.4f"
              % (lab, n, 100.0 * n / len(yva), am, bm, ak, bk, aj, bj))

    print("\n[layer] 整体：model top1 %.4f（平衡acc %.4f）／kNN top1 %.4f（平衡acc %.4f）／major %.4f"
          % (float((m_pred == yva).mean()), macro_recall(yva, m_pred, K),
             float((knn_pred == yva).mean()), macro_recall(yva, knn_pred, K),
             float((maj_pred == yva).mean())))

    # 近邻档 / 离群档 分别总结
    near = dmin < 0.01
    if near.any() and (~near).any():
        print("\n[layer] ★ 近邻档（<0.01，占 %.1f%%）：model %.4f ／ kNN %.4f ／ 差 %+.4f"
              % (100.0 * near.mean(),
                 float((m_pred[near] == yva[near]).mean()),
                 float((knn_pred[near] == yva[near]).mean()),
                 float((m_pred[near] == yva[near]).mean()) - float((knn_pred[near] == yva[near]).mean())))
        far = ~near
        print("[layer] ★ 离群档（≥0.01，占 %.1f%%）：model %.4f ／ kNN %.4f ／ 差 %+.4f"
              % (100.0 * far.mean(),
                 float((m_pred[far] == yva[far]).mean()),
                 float((knn_pred[far] == yva[far]).mean()),
                 float((m_pred[far] == yva[far]).mean()) - float((knn_pred[far] == yva[far]).mean())))
        print("\n[layer] 判读：")
        if float((m_pred[near] == yva[near]).mean()) < 0.95:
            print("  模型在近邻档都远低于 kNN（0.99）→ **模型欠拟合**，加容量/训练更久有效，")
            print("  换观测维度不是当前最优动作。")
        elif float((m_pred[far] == yva[far]).mean()) < 0.5:
            print("  模型在近邻档接近 kNN，但离群档很差 → 表示在离群区不足，需要更丰富的采集。")
        else:
            print("  模型两档都不弱于 kNN → 表示已够用，瓶颈在策略/奖励而非行为克隆。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
