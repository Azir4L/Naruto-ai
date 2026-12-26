# -*- coding: utf-8 -*-
"""标签歧义审计：kNN 判错的时候，究竟错在哪两个类之间。

## 动机

kNN(k=1) 的 top1 是 0.698 —— 也就是「最近邻在 obs34 空间里，标签有 30% 不一致」。
但**不一致不一定是噪声**：`pick_skill()` 按 `(-dps, reach, i, nm)` 排序，
当两个招的 DPS 接近时，胜负由浮点尾数和枚举顺序决定 —— 这种「平手」在
观测里无从分辨，任何模型都学不到，属于**标签本身的任意性**。

## 判据

若 kNN 的错误集中在「DPS 接近、射程接近」的类对之间 → 那些类可以合并/软化，
数据本身没问题；若错误跨越 DPS 差 2 倍以上的类对 → 说明 obs 缺关键状态。

## 输出

- 混淆矩阵 top-N（真实类 → 最近邻类）
- 每个错配对的两招 `dps_table` 实测 dps 与 reach，让「是否平手」可判

```bash
py train/label_ambiguity.py --npz data/bc_all_g_obs34.npz --top 15
```
"""
import argparse
import collections
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "runtime"))

ACTION_NAMES = {
    0: "move_0", 1: "move_1", 2: "move_2", 3: "move_3", 4: "move_4",
    5: "move_5", 6: "move_6", 7: "move_7", 8: "still", 9: "attack",
    10: "skill1", 11: "skill2", 12: "skill3", 13: "sub", 14: "extra",
    15: "summon", 16: "scroll", 17: "c1a", 18: "c1c2", 19: "c2a",
    20: "c3c2", 21: "c3a",
}


def load_dps():
    p = os.path.join(ROOT, "models", "dps_table.json")
    try:
        t = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        print("[amb] 读不到 dps_table.json：%s" % e)
        return {}
    glob_ = t.get("global") or {}
    return {k: {"hit": v.get("hit_rate"), "dmg": v.get("per_attempt"),
                "n": v.get("n")} for k, v in glob_.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    G = np.asarray([str(x) for x in z["groups"]])
    files = np.asarray([g.split("#")[0] for g in G])
    uniq = sorted(set(files.tolist()))

    rng = np.random.RandomState(a.seed)
    n_va = max(1, int(round(len(uniq) * a.holdout)))
    va = set(uniq[i] for i in rng.permutation(len(uniq))[:n_va])
    m_va = np.isin(files, list(va))
    Xtr, ytr = S[~m_va], A[~m_va]
    Xva, yva = S[m_va], A[m_va]

    mu = Xtr.mean(0)
    sd = Xtr.std(0) + 1e-6
    Atr = (Xtr - mu) / sd
    Ava = (Xva - mu) / sd
    d = (Ava * Ava).sum(1)[:, None] - 2.0 * (Ava @ Atr.T) + (Atr * Atr).sum(1)[None, :]
    nn = np.argmin(d, axis=1)
    pred = ytr[nn]
    dnn = d[np.arange(len(nn)), nn]

    ok = (pred == yva)
    print("[amb] val n=%d ；kNN(k=1) 一致 %d（%.4f）不一致 %d（%.4f）"
          % (len(yva), ok.sum(), ok.mean(), (~ok).sum(), (~ok).mean()))

    # 混淆：真实类 → 最近邻类
    conf = collections.Counter()
    for t, p in zip(yva[~ok].tolist(), pred[~ok].tolist()):
        conf[(t, p)] += 1
    base = collections.Counter(yva.tolist())

    dps = load_dps()

    def info(k):
        nm = ACTION_NAMES.get(k, str(k))
        d_ = dps.get(nm) or {}
        return nm, d_.get("dmg"), d_.get("hit")

    print("\n%-28s %5s %6s   %-22s %-22s  dps 比" % ("真实 → 最近邻", "次数", "占该类", "真实招", "最近邻招"))
    print("-" * 118)
    for (t, p), n in conf.most_common(a.top):
        nt, dt, ht = info(t)
        np_, dp, hp = info(p)
        ratio = "—"
        if dt and dp and min(dt, dp) > 0:
            ratio = "%.2fx" % (max(dt, dp) / min(dt, dp))
        print("%-28s %5d %5.1f%%   %-14s(%.4f)  %-14s(%.4f)  %s"
              % ("%s → %s" % (nt, np_), n, 100.0 * n / max(1, base[t]),
                 nt, dt or 0, np_, dp or 0, ratio))

    # 错误是否集中在「dps 接近」的类对
    close = 0
    far = 0
    for (t, p), n in conf.items():
        nt, dt, _ = info(t)
        np_, dp, _ = info(p)
        if dt and dp and min(dt, dp) > 0:
            if max(dt, dp) / min(dt, dp) <= 1.6:
                close += n
            else:
                far += n
    tot = close + far
    print("\n[amb] 错误配对里：DPS 相差 ≤1.6 倍 %d 条（%.1f%%）／相差 >1.6 倍 %d 条（%.1f%%）"
          % (close, 100.0 * close / max(1, tot), far, 100.0 * far / max(1, tot)))
    if close > far:
        print("[amb] 判读：错误主要发生在 DPS 接近的招之间 → 标签本身是「近乎平手」，")
        print("[amb]       可以软化（label smoothing / 合并近邻类），不是观测缺信息。")
    else:
        print("[amb] 判读：错误跨越 DPS 差很大的招 → obs34 缺关键状态，需要加观测。")

    # 距离：不一致样本的最近邻距离 vs 一致样本
    print("\n[amb] 最近邻距离（标准化空间）：一致 p50 %.3f ／ 不一致 p50 %.3f"
          % (float(np.median(dnn[ok])), float(np.median(dnn[~ok]))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
