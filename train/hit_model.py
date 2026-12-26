"""命中预测器：检验 obs34 里是否含有「这一招能不能打中」的信息。

## 为什么做这个

到 2026-11-08 为止，本项目已经四次碰到同一个天花板：

| 实验 | 加的东西 | 决策收益 |
|---|---|---|
| `facing_audit` / `facing_knn` | 朝向（命中率效应真实 +0.196） | Δ 平衡acc +0.011（噪声内） |
| `act_hist_audit` | 动作历史（全样本 +0.113） | 攻击样本 +0.003 |
| `pos_feat_audit` | 6 个站位维度（贴墙/中场/压制） | Δ +0.0003（噪声内） |
| `fit_probe` | 换训练配方 | 训练集 top1 0.70 → 0.999，验证平衡acc 不动 |

**机制是同一个**：标签由 `autoplay.Expert.pick_skill()` 生成，而它按
`(-dps*cover_boost, reach, i, nm)` 排序 —— **不看朝向、不看站位、不看上一拍**。
所以「传感器精度」和「策略上限」是两件事：BC 学的是「专家会怎么选」，
而专家的选择本身与这些量无关。

## 这个脚本要回答的问题

**obs34 里有没有「这一招会打中」的信息？** 如果有，就说明：
  · 信息在观测里，只是专家的策略没用它
  · 换掉标签来源（用结果而不是专家动作）就能突破 BC 天花板

做法：把每次出招当作一个样本，用 `obs34` + 动作 one-hot 预测 `hit`（二分类）。
判据（沿用 `docs/DATA_PROTOCOL.md`）：
  · 按文件留出，多 seed
  · AUC 显著超过 0.5（基线：恒定预测命中率 0.48 时 AUC=0.5）
  · 与「只用动作 identity 的基线」对比 —— 如果 obs34 不带来增量，
    说明命中只由招式本身决定，那么「按招式固定命中率」就是最优策略

## 用法
  py -u train/hit_model.py --glob ".cap/teach-1107-*.jsonl"
  py -u train/hit_model.py --glob ".cap/teach-*.jsonl" --seeds 0,1,2,3,4 --json ckpt/hit_auc.json
"""
import argparse
import glob
import io
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ATK_LO, ATK_HI, ATK_SKIP = 9, 21, 15

# 与 build_bc_atk.py 同口径的 11 个出招类
CLS = [9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 21]
CIDX = {v: i for i, v in enumerate(CLS)}


def auc(y, s):
    """AUC = P(score_正 > score_负)，用秩公式（处理并列）。"""
    y = np.asarray(y).astype(np.int64)
    s = np.asarray(s, dtype=np.float64)
    n1 = int(y.sum())
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s), dtype=np.float64)
    ranks[order] = np.arange(1, len(s) + 1)
    # 并列取平均秩
    ss = s[order]
    i = 0
    while i < len(ss):
        j = i
        while j + 1 < len(ss) and ss[j + 1] == ss[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def build(files, dim=34):
    S, A, H, D, G = [], [], [], [], []
    for f in files:
        base = os.path.basename(f)
        with io.open(f, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                a = int(r.get("action", -1))
                if not (ATK_LO <= a <= ATK_HI and a != ATK_SKIP):
                    continue
                o = r.get("obs34") if dim == 34 else r.get("obs")
                if not o or len(o) != dim:
                    continue
                if not all(np.isfinite(o)):
                    continue
                # hit 可能是 bool / 0-1
                h = r.get("hit")
                if h is None:
                    continue
                S.append([float(v) for v in o])
                A.append(a)
                H.append(1.0 if h else 0.0)
                D.append(float(r.get("dmg") or 0.0))
                G.append(base)
    return (np.asarray(S, dtype=np.float32), np.asarray(A, dtype=np.int64),
            np.asarray(H, dtype=np.float32), np.asarray(D, dtype=np.float32),
            np.asarray(G))


def onehot(A, n=22):
    M = np.zeros((len(A), n), dtype=np.float32)
    M[np.arange(len(A)), A] = 1.0
    return M


def fit_logreg(Xtr, ytr, epochs=300, lr=0.5, l2=1e-3):
    """牛顿法太麻烦，用全批梯度下降 + 标准化。数据量 1 万级，足够。"""
    mu = Xtr.mean(0)
    sd = Xtr.std(0) + 1e-6
    A = (Xtr - mu) / sd
    w = np.zeros(A.shape[1], dtype=np.float64)
    b = 0.0
    n = len(A)
    for _ in range(epochs):
        z = A @ w + b
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        g = p - ytr
        w -= lr * (A.T @ g / n + l2 * w)
        b -= lr * float(g.mean())
    return mu, sd, w, b


def predict(model, X):
    mu, sd, w, b = model
    z = ((X - mu) / sd) @ w + b
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/teach-*.jsonl")
    ap.add_argument("--dim", type=int, default=34, choices=[24, 34])
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    files = sorted(f for f in glob.glob(a.glob) if not f.endswith("-reattr.jsonl"))
    S, A, H, D, G = build(files, a.dim)
    if len(S) < 50:
        print("[hit] 样本太少：%d" % len(S))
        return 1
    print("[hit] 文件 %d / 出招样本 %d / 命中率 %.4f / 平均伤害 %.4f"
          % (len(files), len(S), H.mean(), D.mean()))

    # 逐招命中率（这是「不用观测」的基线策略能做到的最好水平）
    print("\n逐招命中率（按招式固定策略的天花板）：")
    best_fixed, best_rate = None, -1.0
    for c in CLS:
        m = A == c
        if m.sum() < 10:
            continue
        rate = float(H[m].mean())
        print("   %-8s n=%-5d hit %.3f  dmg avg %.4f  hit×dmg %.4f"
              % (str(c), int(m.sum()), rate, float(D[m].mean()),
                 rate * float(D[m].mean())))
        if rate > best_rate:
            best_fixed, best_rate = c, rate
    print("   → 单招最优：%s（命中率 %.3f）" % (best_fixed, best_rate))

    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    OH = onehot(A)
    sets = [("仅动作(one-hot)", OH), ("obs%d" % a.dim, S),
            ("obs%d+动作" % a.dim, np.hstack([S, OH]))]
    res = {}
    print("\n=== 命中预测（按文件留出，5 seed）===")
    print("%-18s %-22s %-14s" % ("特征", "AUC mean±std", "logloss mean±std"))
    for nm, M in sets:
        au, ll = [], []
        for sd in seeds:
            ufiles = np.asarray(sorted(set(G.tolist())))
            rng = np.random.RandomState(sd)
            idx = rng.permutation(len(ufiles))
            nva = max(1, int(round(len(ufiles) * a.holdout)))
            vaf = set(ufiles[idx[:nva]].tolist())
            va = np.array([g in vaf for g in G.tolist()])
            tr = ~va
            model = fit_logreg(M[tr], H[tr])
            p = predict(model, M[va])
            au.append(auc(H[va], p))
            eps = 1e-9
            ll.append(float(-np.mean(H[va] * np.log(p + eps) + (1 - H[va]) * np.log(1 - p + eps))))
        print("%-18s %.4f±%.4f          %.4f±%.4f"
              % (nm, np.mean(au), np.std(au), np.mean(ll), np.std(ll)))
        res[nm] = {"auc": float(np.mean(au)), "auc_std": float(np.std(au)),
                   "ll": float(np.mean(ll))}

    base_ll = float(-np.mean(H * np.log(H.mean() + 1e-9) + (1 - H) * np.log(1 - H.mean() + 1e-9)))
    print("\n基线：恒定预测（logloss %.4f，AUC 0.5）" % base_ll)
    d = res["obs%d+动作" % a.dim]["auc"] - res["仅动作(one-hot)"]["auc"]
    print("Δ AUC（obs 相对纯动作）= %+.4f" % d)
    print("★ 判读：")
    print("  · 若 obs 组 AUC 明显 > 0.5 且 Δ > 0.05 → 观测里有命中信息，专家没用它")
    print("  · 若仅动作组 ≈ 最佳、Δ ≈ 0 → 命中主要由招式决定，需靠『优化招式选择时机』而非『看得更多』")

    if a.json:
        res["base_logloss"] = base_ll
        res["delta_auc"] = float(d)
        with io.open(a.json, "w", encoding="utf-8") as f:
            f.write(json.dumps(res, ensure_ascii=False, indent=1))
        print("\n[hit] ->", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
