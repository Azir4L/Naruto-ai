# -*- coding: utf-8 -*-
"""重复帧审计 + 排除自身后的真实 kNN 天花板。

## 为什么要做

`label_ambiguity.py` 输出：kNN 一致样本的最近邻距离 p50 = **0.000**，
不一致样本 1.008。如果一致样本的最近邻就是「自己或完全相同的帧」，
那 kNN 的 0.698 只是**记忆**，不是泛化 —— 天花板被高估。

三种情况要分开：

| 情况 | 含义 |
|---|---|
| 最近邻距离 ≈ 0 且标签相同 | 重复帧（同一帧被记多次）→ 无信息，应从分母里去掉 |
| 最近邻距离 ≈ 0 但标签不同 | **真矛盾**（同观测不同标签）→ 表示不足的硬证据 |
| 最近邻距离 > 0.3 | 真正的泛化邻居 |

## 输出

- 重复帧占比（距离 < 1e-3 / < 1e-2 / < 0.1 三档）
- 去掉重复帧后重算的 kNN 一致率（这才是可比的「泛化天花板」）
- 矛盾对（距离 ≈ 0 但标签不同）的清单

```bash
py train/dup_audit.py --npz data/bc_all_g_obs34.npz
```
"""
import argparse
import collections
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION_NAMES = {
    8: "still", 9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
    13: "sub", 14: "extra", 15: "summon", 16: "scroll", 17: "c1a",
    18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tol", type=float, default=1e-2,
                    help="标准化空间里判定「同一帧」的距离阈值")
    ap.add_argument("--split-key", default="file", choices=["group", "file"])
    ap.add_argument("--train-split", action="store_true",
                    help="复用 train_bc_num.split_by_group，与训练同一份 val")
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    G = np.asarray([str(x) for x in z["groups"]])

    print("[dup] %s：%d 样本" % (os.path.basename(a.npz), len(A)))

    # ---------------------------------------------------------------- 1) 重复帧
    # 用精确的 float32 字节比对（比距离更快也更准）
    seen = collections.defaultdict(set)
    n_dup = 0
    for i in range(len(S)):
        key = S[i].tobytes()
        if key in seen:
            seen[key].add(int(A[i]))
            n_dup += 1
        else:
            seen[key] = {int(A[i])}
    n_uniq = len(seen)
    conflicts = {k: v for k, v in seen.items() if len(v) > 1}
    print("[dup] 完全重复帧 %d 条（%.1f%%），唯一观测 %d 个 → 每观测平均 %.2f 条"
          % (n_dup, 100.0 * n_dup / len(S), n_uniq, len(S) / max(1, n_uniq)))
    print("[dup] ★ 同观测不同标签（真矛盾）：%d 个唯一观测，占全部唯一观测 %.2f%%"
          % (len(conflicts), 100.0 * len(conflicts) / max(1, n_uniq)))
    if conflicts:
        cnt = collections.Counter()
        for k, vs in conflicts.items():
            cnt[tuple(sorted(vs))] += 1
        print("[dup] 矛盾组合 top8（同一帧被记成不同动作）：")
        for combo, c in cnt.most_common(8):
            names = "+".join(ACTION_NAMES.get(x, str(x)) for x in combo)
            print("     %-34s %d 个观测" % (names, c))

    # ---------------------------------------------------------------- 2) 留出去重
    files = np.asarray([g.split("#")[0] for g in G])
    uniq_files = sorted(set(files.tolist()))
    if a.train_split:
        from train_bc_num import split_by_group as _sbg
        _tr, _va = _sbg(G, a.holdout, seed=a.seed, key=a.split_key)
        m_va = np.zeros(len(G), dtype=bool)
        m_va[np.asarray(_va, dtype=int)] = True
        print("[dup] 与 train_bc_num 同切分（key=%s, val_split=%.2f, seed=%d）"
              % (a.split_key, a.holdout, a.seed))
    else:
        rng = np.random.RandomState(a.seed)
        n_va = max(1, int(round(len(uniq_files) * a.holdout)))
        va = set(uniq_files[i] for i in rng.permutation(len(uniq_files))[:n_va])
        m_va = np.isin(files, list(va))

    def knn_rate(Xtr, ytr, Xva, yva, tag):
        mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-6
        Atr = (Xtr - mu) / sd
        Ava = (Xva - mu) / sd
        d = (Ava * Ava).sum(1)[:, None] - 2.0 * (Ava @ Atr.T) + (Atr * Atr).sum(1)[None, :]
        nn = np.argmin(d, axis=1)
        dmin = d[np.arange(len(nn)), nn]
        pred = ytr[nn]
        ok = pred == yva
        # 分档：邻居是「几乎同一帧」还是「真泛化」
        near = dmin < a.tol
        print("  %-30s n=%-5d 一致 %-6.4f ｜ 邻居距离<%.3f 的 %5.1f%%（其中一致 %-6.4f）"
              % (tag, len(yva), ok.mean(), a.tol, 100.0 * near.mean(),
                 ok[near].mean() if near.any() else float("nan")))
        far = ~near
        if far.any():
            print("  %-30s %-33s 真泛化邻居 %5.1f%% 一致 %-6.4f"
                  % ("", "", 100.0 * far.mean(), ok[far].mean()))
        return ok.mean(), (ok[near].mean() if near.any() else float("nan")), \
            (ok[far].mean() if far.any() else float("nan"))

    print("\n[dup] kNN(k=1) 一致率（按文件留出）：")
    r_all = knn_rate(S[~m_va], A[~m_va], S[m_va], A[m_va], "全部样本")

    # 训练侧去重（每个唯一观测只留一条）—— 检验「重复样本是否抬高了指标」
    keep = []
    seen2 = set()
    for i in np.where(~m_va)[0]:
        k = S[i].tobytes()
        if k in seen2:
            continue
        seen2.add(k)
        keep.append(i)
    keep = np.asarray(keep)
    print("  （训练侧去重：%d → %d 条）" % ((~m_va).sum(), len(keep)))
    r_dedup = knn_rate(S[keep], A[keep], S[m_va], A[m_va], "训练侧去重")

    # 验证侧也去重（只留第一次出现的）
    vkeep = []
    seen3 = set()
    for i in np.where(m_va)[0]:
        k = S[i].tobytes()
        if k in seen3:
            continue
        seen3.add(k)
        vkeep.append(i)
    vkeep = np.asarray(vkeep)
    print("  （两侧都去重：验证 %d → %d 条）" % (m_va.sum(), len(vkeep)))
    r_both = knn_rate(S[keep], A[keep], S[vkeep], A[vkeep], "两侧都去重")

    print("\n[dup] 判读：")
    print("  全部样本   一致率 %.4f" % r_all[0])
    print("  近邻(<%.3f)一致率 %.4f   真泛化邻居一致率 %.4f" % (a.tol, r_all[1], r_all[2]))
    print("  两侧去重后 一致率 %.4f   真泛化邻居一致率 %.4f" % (r_both[0], r_both[2]))
    if not np.isnan(r_both[2]) and r_both[2] < r_all[0] - 0.03:
        print("  ★ 去重后显著下降 → 之前的 0.698 有一部分是「记住重复帧」，")
        print("    真实泛化天花板是 %.4f，应以它为准对比模型。" % r_both[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
