# -*- coding: utf-8 -*-
"""按忍者分训 vs 混训的判决实验（用户 2026-12-13：每个忍者玩法/技能组都不同）。

三问，一次跑完：
  A 组内分训：只用该忍者的样本，按文件留出验证
  B 混训：用所有其他忍者的样本训练，在**同一个验证集**上评估
     → A > B 才证明「按忍者分开训」有收益，A ≈ B 说明 24 维观测里忍者差异不承载信息
  C 跨忍者迁移：训 A 测 B，用来看「同一个策略换忍者还能不能用」

判据（AGENTS.md §1）：|Δ| > 2σ 才算真信号，σ 取 8 seed 的跨 seed 标准差。
用法：
  py -u scripts/ninja_eval.py --npz data/bc_live3.npz
  py -u scripts/ninja_eval.py --npz data/bc_live3.npz --min-n 250
"""
import os, sys, json, argparse
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_ROOT, "runtime"))

import numpy as np
import pipeline as P


def load(npz):
    z = np.load(npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    U = np.asarray(z["usable"]).astype(bool)
    N = np.asarray(z["ninjas"]) if "ninjas" in z else np.array(["?"] * len(A))
    return S[U], A[U], G[U], N[U]


def fname(g):
    return str(g).split("#")[0]


def val_files_of(files, stride=3):
    uf = sorted(set(files))
    if len(uf) <= 1:
        return set()
    return set(f for i, f in enumerate(uf) if i % stride == 0)


def run(tag, S, A, tr, va, seeds, epochs):
    if len(tr) < 100 or len(va) < 30:
        return None
    res, _ = P.train_eval(S, A, np.asarray(tr), np.asarray(va), list(range(seeds)), epochs, ret_dist=True)
    res = np.asarray(res, float)
    m, sd = float(res.mean()), float(res.std(ddof=1)) if len(res) > 1 else 0.0
    sig = 2.0 * sd / np.sqrt(len(res))
    return {"tag": tag, "mean": m, "sd": sd, "sigma": sig, "n_tr": len(tr), "n_va": len(va)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default="data/bc_live3.npz")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--min-n", type=int, default=250, help="样本数达标的忍者才参与判决")
    ap.add_argument("--cross", action="store_true", default=True, help="跑 C 跨忍者迁移")
    a = ap.parse_args()

    S, A, G, N = load(a.npz)
    files = np.array([fname(g) for g in G])
    cnt = Counter(N.tolist())
    print("=" * 66)
    print("样本 %d ｜ 忍者组 %d ｜ 动作类别 %d" % (len(A), len(cnt), len(set(A.tolist()))))
    for k, c in cnt.most_common():
        nf = len(set(files[N == k].tolist()))
        print("  %-14s %5d 样本  %2d 文件  %s"
              % (k, c, nf, "可判" if c >= a.min_n else "太少，跳过"))
    print("=" * 66)

    # 多数类基线（全局）
    maj = Counter(A.tolist()).most_common(1)[0][1] / len(A)
    print("全局多数类基线 acc = %.4f\n" % maj)

    big = [k for k, c in cnt.most_common() if c >= a.min_n and len(set(files[N == k].tolist())) >= 2]
    rows = []
    for k in big:
        m_in = (N == k)
        vf = val_files_of(files[m_in].tolist())
        idx = np.arange(len(A))
        va = idx[m_in & np.isin(files, sorted(vf))]
        trA = idx[m_in & ~np.isin(files, sorted(vf))]
        trB = idx[(~np.isin(files, sorted(vf)))]          # 混训：所有忍者的训练文件
        # B 去掉验证忍者自己的训练文件 → 排除「同忍者信息通过其他文件泄漏」
        trB_only = idx[(~m_in) & (~np.isin(files, sorted(vf)))]
        rA = run(k + "/组内分训", S, A, trA, va, a.seeds, a.epochs)
        rB = run(k + "/混训(含同忍者)", S, A, trB, va, a.seeds, a.epochs)
        rC = run(k + "/纯异忍者训", S, A, trB_only, va, a.seeds, a.epochs)
        for r in (rA, rB, rC):
            if r:
                rows.append(r)
        print("[%s] 验证 %d 样本（%d 文件）" % (k, len(va), len(vf)))
        for r in (rA, rB, rC):
            if not r:
                print("    %-18s 样本不足，跳过" % k)
                continue
            print("    %-18s acc %.4f ± %.4f（2σ=%.4f）  tr=%d"
                  % (r["tag"].split("/")[-1], r["mean"], r["sd"], r["sigma"], r["n_tr"]))
        if rA and rB:
            d = rA["mean"] - rB["mean"]
            lim = 2.0 * np.hypot(rA["sigma"], rB["sigma"]) / 2.0
            v = "组内分训更好" if d > lim else ("混训更好" if d < -lim else "噪声内（无差别）")
            print("    ⇒ Δ(组内-混训) = %+.4f  判：%s\n" % (d, v))

    if a.cross and len(big) >= 2:
        print("-" * 66)
        print("C 跨忍者迁移（训全部 A 忍者 → 测全部 B 忍者）")
        for i in range(len(big)):
            for j in range(len(big)):
                if i == j:
                    continue
                ka, kb = big[i], big[j]
                tr = np.where(N == ka)[0]
                va = np.where(N == kb)[0]
                r = run("%s→%s" % (ka, kb), S, A, tr, va, a.seeds, a.epochs)
                if r:
                    print("  %-14s → %-14s acc %.4f ± %.4f" % (ka, kb, r["mean"], r["sd"]))

    os.makedirs(os.path.join(_ROOT, "reports"), exist_ok=True)
    out = os.path.join(_ROOT, "reports", "NINJA_SPLIT.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("# 按忍者分训 vs 混训 判决\n\n")
        f.write("数据：%s ｜ 样本 %d ｜ 全局多数类 %.4f\n\n" % (a.npz, len(A), maj))
        f.write("| 实验 | acc | sd | 2σ | n_tr | n_va |\n|---|---|---|---|---|---|\n")
        for r in rows:
            f.write("| %s | %.4f | %.4f | %.4f | %d | %d |\n"
                    % (r["tag"], r["mean"], r["sd"], r["sigma"], r["n_tr"], r["n_va"]))
    print("\n写出 reports/NINJA_SPLIT.md")


main()
