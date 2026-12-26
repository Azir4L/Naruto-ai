"""离线策略对比：专家的选择 vs 用 hit 模型选 —— 谁的实际收益更高。

## 背景（为什么做这个）

`train/hit_model.py` 刚测出：**obs34 能预测「这一招会不会打中」，AUC 0.6185**
（基线 0.5，纯动作 one-hot 只有 0.5584，加了 obs34 多 +0.0697）。

而 `autoplay.Expert.pick_skill()` 的策略与 obs34 里这些信息**无关**
（它按 `(-dps*cover_boost, reach, i, nm)` 排，不看朝向、不看站位、不看是否够得着）。
这解释了此前四连败的机制：**观测里有信息，但标签（专家动作）不含它**。

## 本脚本做什么

把每次出招当成一个「可选择的选项」，在同一份观测上比三种策略的实际收益
（用日志里的真值 `hit` / `dmg`，不需要碰设备）：

  A) **expert**：日志里专家实际选的那一招 = 现状基线
  B) **best_fixed**：永远选历史命中×伤害最高的那一招（不看观测）
  C) **hit-aware**：用 hit 模型在 11 个候选动作上逐一打分，取期望伤害最高者

判据：C 的「实际平均伤害」是否显著高于 A（按文件留出 + 多 seed + 2σ）。

## 用法
  py -u train/policy_compare.py --glob ".cap/teach-*.jsonl"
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

from hit_model import CLS, build, fit_logreg, predict, onehot  # noqa: E402

# obs34 后 10 维是 CD 就绪位，顺序见 runtime/obs_contract.py 的 CD_KEYS
CD_KEYS = ["skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a",
           "scroll", "sub"]
CD_COL = {k: 24 + i for i, k in enumerate(CD_KEYS)}
# 动作号 → CD 键（只有这些招有 CD 闸门；attack 无 CD、连招与技能同源）
ACT_CD = {10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
          16: "scroll", 17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

# 射程（runtime/autoplay.py 的 reach_of() 实测值 = 标称 + 冲刺）
REACH = {9: 2.88, 10: 6.62, 11: 3.30, 12: 4.14, 13: 2.00, 16: 1.20,
         17: 2.70, 18: 0.90, 19: 0.90, 20: 7.38, 21: 6.95}
I_DIST = 19
DIST_NORM = 15.727


def split_files(G, seed, holdout=0.34):
    ufiles = np.asarray(sorted(set(G.tolist())))
    rng = np.random.RandomState(seed)
    idx = rng.permutation(len(ufiles))
    nva = max(1, int(round(len(ufiles) * holdout)))
    vaf = set(ufiles[idx[:nva]].tolist())
    va = np.array([g in vaf for g in G.tolist()])
    return ~va, va


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/teach-*.jsonl")
    ap.add_argument("--dim", type=int, default=34, choices=[24, 34])
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    files = sorted(f for f in glob.glob(a.glob) if not f.endswith("-reattr.jsonl"))
    S, A, H, D, G = build(files, a.dim)
    print("[cmp] 文件 %d / 出招样本 %d / 命中率 %.4f / 平均伤害 %.4f"
          % (len(files), len(S), H.mean(), D.mean()))

    n_cls = len(CLS)
    OH = onehot(A)
    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]

    rows = []
    for sd in seeds:
        tr, va = split_files(G, sd)

        # ★ 期望伤害的正确分解（第一版写错过，导致 est 只有 real 的一半）：
        #     E[D | 选第 c 招] = P(hit | c) × E[D | hit, c]
        #   `D` 是「命中才有伤害」，所以 mean(D | c) 里已经含了大量 0。
        #   第一版写成 `dmg_of[c] * hitrate[c]` → 把 0 算了两遍，估计值系统性减半。
        dmg_hit_of = {}      # E[D | hit, c]
        hit_of = {}          # P(hit | c)
        dmg_of = {}          # E[D | c]（部署时的真实期望，作对照）
        for c in CLS:
            m_tr = tr & (A == c)
            m_hit = m_tr & (H > 0.5)
            if m_tr.sum() >= 5:
                hit_of[c] = float(H[m_tr].mean())
                dmg_of[c] = float(D[m_tr].mean())
                dmg_hit_of[c] = (float(D[m_hit].mean()) if m_hit.sum() >= 3
                                 else float(D[tr & (H > 0.5)].mean()))
            else:
                hit_of[c] = float(H[tr].mean())
                dmg_of[c] = float(D[tr].mean())
                dmg_hit_of[c] = float(D[tr & (H > 0.5)].mean())
            dmg_hit_of[c] = dmg_hit_of[c] if np.isfinite(dmg_hit_of[c]) else 0.0

        # 训练一个 hit 模型（obs + 动作 one-hot）
        M = np.hstack([S, OH])
        model = fit_logreg(M[tr], H[tr])

        va_idx = np.flatnonzero(va)
        base_obs = S[va_idx]
        n = len(va_idx)
        cand = np.zeros((n * n_cls, base_obs.shape[1] + 22), dtype=np.float32)
        for j, c in enumerate(CLS):
            sl = slice(j * n, (j + 1) * n)
            cand[sl, :base_obs.shape[1]] = base_obs
            cand[sl, base_obs.shape[1] + c] = 1.0
        p_hit = predict(model, cand).reshape(n_cls, n)
        exp_dmg = np.zeros_like(p_hit)
        for j, c in enumerate(CLS):
            exp_dmg[j] = p_hit[j] * dmg_hit_of[c]

        # ★ 必须加 CD 闸门 + 射程闸门，否则策略退化成「永远选伤害最高的那一招」。
        #   CD：obs34 后 10 维就是 CD 就绪位（决策前快照），直接当硬掩码。
        #   射程：obs34[19] = dist / DIST_NORM；够不着就必然打空，模型本应学到，
        #        但外推区不可靠，所以显式加硬约束（与部署时 pick_skill 同语义）。
        mask = np.ones_like(exp_dmg, dtype=bool)
        dist = S[va_idx, I_DIST] * DIST_NORM
        for j, c in enumerate(CLS):
            col = CD_COL.get(ACT_CD.get(c, ""))
            if col is not None:
                mask[j] &= (S[va_idx, col] > 0.5)
            mask[j] &= (dist <= REACH.get(c, 0.9) + 1e-6)
        exp_masked = np.where(mask, exp_dmg, -1.0)
        pick = np.argmax(exp_masked, axis=0)
        pick_action = np.asarray(CLS)[pick]
        n_masked_fallback = int((~mask.any(axis=0)).sum())

        # ★ B 也必须在同一套闸门下比，否则不公平（第一版 B 无视 CD/射程，
        #   估计值 0.0507 里包含了大量「CD 没好也硬算一次命中」的虚增）。
        #   正确做法：B = 只按训练集期望伤害排序、不看观测（p_hit 恒 = 1）。
        flat = np.asarray([dmg_of[c] for c in CLS], dtype=np.float64)[:, None]
        b_masked = np.where(mask, np.repeat(flat, n, axis=1), -1.0)
        b_pick = np.argmax(b_masked, axis=0)
        b_action = np.asarray(CLS)[b_pick]
        est_B = float(b_masked.max(axis=0).mean())

        real = D[va_idx]                                     # A 的真实收益
        # A 的估计收益 = 专家实际选的那一招的期望伤害
        est_A = float(np.mean([exp_dmg[CLS.index(int(A[i])), k]
                               for k, i in enumerate(va_idx)]))
        # C hit-aware
        est_C = float(exp_masked.max(axis=0).mean())
        rows.append({
            "seed": sd,
            "n_va": int(n),
            "real_A": float(real.mean()),
            "est_A": est_A,
            "est_B": est_B,
            "est_C": est_C,
            "pick_hist": {int(c): int((pick_action == c).sum()) for c in CLS},
            "n_all_masked": n_masked_fallback,
            "best_fixed": int(np.asarray(CLS)[int(np.argmax(flat))]),
        })
        print("  seed=%d  n=%d  真实(专家)%.5f  估计: 专家 %.5f / 固定最优 %d %.5f / hit-aware %.5f"
              % (sd, n, real.mean(), est_A, int(np.asarray(CLS)[int(np.argmax(flat))]), est_B, est_C))

    print("\n=== 汇总（%d seed）===" % len(seeds))
    for k, nm in (("est_A", "A 专家实际选择"), ("est_B", "B 固定最优招"),
                  ("est_C", "C hit-aware 逐样本选")):
        arr = np.array([r[k] for r in rows])
        print("  %-22s %.5f ± %.5f" % (nm, arr.mean(), arr.std()))
    d = np.array([r["est_C"] - r["est_A"] for r in rows])
    pooled = math.sqrt((np.var([r["est_C"] for r in rows], ddof=1) +
                        np.var([r["est_A"] for r in rows], ddof=1)) / 2.0)
    thr = 2.0 * pooled / math.sqrt(len(rows))
    print("  Δ(C − A) = %+.5f ± %.5f   2σ/√n 阈值 %.5f → %s"
          % (d.mean(), d.std(ddof=1) if len(d) > 1 else 0.0, thr,
             "真信号" if abs(d.mean()) > thr else "落在噪声内"))
    print("\n  C 的选择分布（seed=%d）：%s"
          % (rows[0]["seed"], rows[0]["pick_hist"]))

    if a.json:
        with io.open(a.json, "w", encoding="utf-8") as f:
            f.write(json.dumps(rows, ensure_ascii=False, indent=1))
        print("\n[cmp] ->", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
