# -*- coding: utf-8 -*-
"""观测表示的天花板：用 kNN 在 obs34 空间里测「同一位置该出什么招」的可分性。

## 为什么需要它

`eval_bc.py` 给出平衡 acc 0.78~0.93，但**不知道离天花板还有多远**。
如果 kNN（无参数、纯记忆）也能到 0.78，说明瓶颈在**观测表示**（obs34 里缺信息），
继续堆数据没用；如果 kNN 只有 0.55 而模型 0.78，说明表示够用，瓶颈在样本量/容量。

## 做法

按**文件留出**切分（与 `eval_bc.py --split-key file` 一致），
在训练集里找每个验证样本的 k 个最近邻（欧氏距离，特征标准化），
用邻居的动作投票预测。输出：

- `knn_k1 / knn_k5 / knn_k15` 的 top1 与 **平衡 acc**（macro recall）
- 与 `ab_multi.py` 的模型结果并列，直接看差距

## 判读

- kNN 平衡 acc ≈ 模型 → **撞表示天花板**，改观测（加维度/换特征），不要加数据
- kNN 明显低于模型 → 表示够用，继续加数据或调容量
- kNN 接近 1/K（基线）→ obs34 在这个切分下根本不含判别信息，得先查采集

```bash
py train/ceiling.py --npz data/bc_all_g_obs34.npz
py train/ceiling.py --npz data/bc_all_g_obs34.npz --ks 1,5,15,50
```
"""
import argparse
import collections
import os
import sys

import numpy as np


def macro_recall(y_true, y_pred):
    """平衡准确率 = 各类 recall 的算术平均。"""
    cls = sorted(set(y_true.tolist()))
    rec = []
    for c in cls:
        m = (y_true == c)
        if m.sum():
            rec.append(float((y_pred[m] == c).mean()))
    return (float(np.mean(rec)) if rec else 0.0), cls, [float(r) for r in rec]


def knn_predict(Xtr, ytr, Xva, k):
    """暴力 kNN（样本量 ~1 万 / 维度 34，一次矩阵乘就够，不需要 sklearn）。"""
    # 标准化：用训练集统计量
    mu = Xtr.mean(0)
    sd = Xtr.std(0) + 1e-6
    A = (Xtr - mu) / sd
    B = (Xva - mu) / sd
    # 距离 = |a|^2 + |b|^2 - 2ab，只关心排序
    d = (B * B).sum(1)[:, None] - 2.0 * (B @ A.T) + (A * A).sum(1)[None, :]
    idx = np.argpartition(d, kth=min(k, d.shape[1] - 1), axis=1)[:, :k]
    out = np.empty(len(Xva), dtype=ytr.dtype)
    for i in range(len(Xva)):
        votes = ytr[idx[i]]
        c = collections.Counter(votes.tolist())
        out[i] = c.most_common(1)[0][0]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--ks", default="1,5,15")
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    # ★ 2026-11-10：与 train_bc_num 完全同切分（协议第 1 条：两侧切分不一致等于换了 val）
    ap.add_argument("--split-key", default="file", choices=["group", "file"])
    ap.add_argument("--train-split", action="store_true",
                    help="复用 train_bc_num.split_by_group；此时 --holdout 就是训练的 --val-split")
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    if "groups" in z.files:
        G = np.asarray([str(x) for x in z["groups"]])
    elif "files" in z.files:
        G = np.asarray([str(x) for x in z["files"]])
    else:
        print("[ceiling] npz 里没有 groups/files，无法按文件留出")
        return 2

    files = np.asarray([g.split("#")[0] for g in G])
    if a.train_split:
        from train_bc_num import split_by_group as _sbg
        _tr, _va = _sbg(G, a.holdout, seed=a.seed, key=a.split_key)
        m_va = np.zeros(len(G), dtype=bool)
        m_va[np.asarray(_va, dtype=int)] = True
        m_tr = ~m_va
        _key = files if a.split_key == "file" else G
        uniq = sorted(set(_key.tolist()))
        va_files = set(_key[m_va].tolist())
        print("[ceiling] 与 train_bc_num 同切分（key=%s, val_split=%.2f, seed=%d）"
              % (a.split_key, a.holdout, a.seed))
    else:
        uniq = sorted(set(files.tolist()))
        rng = np.random.RandomState(a.seed)
        order = rng.permutation(len(uniq))
        n_va = max(1, int(round(len(uniq) * a.holdout)))
        va_files = set(uniq[i] for i in order[:n_va])
        m_va = np.isin(files, list(va_files))
        m_tr = ~m_va
    Xtr, ytr = S[m_tr], A[m_tr]
    Xva, yva = S[m_va], A[m_va]

    # 有限性检查（坐标 NaN 帧不能进 kNN）
    ok_tr = np.isfinite(Xtr).all(1)
    ok_va = np.isfinite(Xva).all(1)
    if not ok_va.all():
        print("[ceiling] 验证集 %d / %d 帧含 NaN，已剔除" % (int((~ok_va).sum()), len(ok_va)))
    Xtr, ytr = Xtr[ok_tr], ytr[ok_tr]
    Xva, yva = Xva[ok_va], yva[ok_va]

    print("[ceiling] 文件留出：%d 个训练文件 / %d 个验证文件" %
          (len(uniq) - len(va_files), len(va_files)))
    print("[ceiling] 样本：train %d / val %d ；类别 %d ；多数类基线 %.4f" %
          (len(ytr), len(yva), len(set(yva.tolist())),
           float(collections.Counter(yva.tolist()).most_common(1)[0][1]) / max(1, len(yva))))

    # 全局多数类作为底线
    top = collections.Counter(ytr.tolist()).most_common(1)[0][0]
    base_pred = np.full(len(yva), top, dtype=yva.dtype)
    b_acc, cls, _ = macro_recall(yva, base_pred)
    print("\n%-10s top1    平衡acc" % "major")
    print("%-10s %.4f  %.4f" % ("major", float((base_pred == yva).mean()), b_acc))

    print("\n%-10s top1    平衡acc   逐类recall" % "kNN")
    print("-" * 78)
    best = None
    for k in [int(x) for x in a.ks.split(",") if x.strip()]:
        pred = knn_predict(Xtr, ytr, Xva, k)
        t1 = float((pred == yva).mean())
        acc, cls, rec = macro_recall(yva, pred)
        print("%-10s %.4f  %.4f   %s" % ("k=%d" % k, t1, acc,
                                         " ".join("%d:%.2f" % (c, r) for c, r in zip(cls, rec))))
        if best is None or acc > best[1]:
            best = (k, acc, t1)

    print("\n[ceiling] 表示天花板（kNN 最好一档）= 平衡acc %.4f （k=%d）" % (best[1], best[0]))
    print("[ceiling] 判读：模型若已接近此值 → 瓶颈在 obs34 表示，加数据无用；")
    print("[ceiling]       模型若明显高于此值 → 表示够用，继续加数据/容量。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
