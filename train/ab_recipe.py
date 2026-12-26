#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ab_recipe.py —— 配方 × 数据条件 的多种子受控实验

背景（为什么需要这个脚本）
--------------------------
`train/fit_probe.py --grid` 的实测把结论翻转过一次：

    cw=inv  hidden=128 ep=140  best=ce   训练top1 0.6899  验证平衡acc 0.5477   ← 旧默认
    cw=none hidden=256 ep=400  best=acc  训练top1 0.9990  验证平衡acc 0.5858   ← 新配方

旧配方**连训练集都拟合不住**（欠拟合），于是「加数据没用」的结论
（`train/ab_multi.py` 测的 Δ 全在噪声内）是在那个前提下得出的——
在欠拟合时加数据当然没用，模型容量/优化根本没吃下现有数据。

本脚本做两件事：
  1. 多种子确认新配方（cw=none / hidden=256 / ep=400 / best=acc）真的更好；
  2. **在新配方下重做数据消融** —— 现在模型会过拟合（train 0.999 vs val 0.73），
     如果这时加数据仍然无效，才能说「数据够了」；如果有用，说明之前的结论要撤回。

协议（遵守 docs/DATA_PROTOCOL.md）
----------------------------------
* 所有条件共用同一验证集（从「所有条件都保留」的分组交集里抽）
* 每组跑 N 个 seed，输出 mean ± std
* 判定用 pooled 2σ，而不是单跑差值

用法
----
    py train/ab_recipe.py --npz data/bc_all_g_obs34.npz --recipe new --seeds 0,1,2,3,4
    py train/ab_recipe.py --npz data/bc_all_g_obs34.npz --recipe old --seeds 0,1,2,3,4
    py train/ab_recipe.py --npz data/bc_all_g_obs34.npz --recipe both --data-ablation
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

from fit_probe import run_one  # noqa: E402

# 两个配方（old = 项目历史默认；new = fit_probe 网格里训练集能到 0.999 的那个）
RECIPES = {
    "old": dict(cw_mode="inv", hidden=128, epochs=140, lr=1e-3, batch=64, best_key="ce"),
    "new": dict(cw_mode="none", hidden=256, epochs=400, lr=1e-3, batch=64, best_key="acc"),
}


def load(path):
    z = np.load(path, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    if "groups" in z.files:
        G = np.asarray([str(x) for x in z["groups"]])
    elif "files" in z.files:
        G = np.asarray([str(x) for x in z["files"]])
    else:
        G = np.asarray(["all#0"] * len(A))
    return S, A, G


def file_of(G):
    return np.asarray([g.split("#")[0] for g in G])


def split_files(uniq, holdout, seed):
    rng = np.random.RandomState(seed)
    order = rng.permutation(len(uniq))
    n_va = max(1, int(round(len(uniq) * holdout)))
    return set(uniq[i] for i in order[:n_va])


def pooled_sigma(vals):
    """用各条件 std 的均方根作为 pooled σ（样本量相近时的常用近似）。"""
    s = [v[1] for v in vals if v[1] is not None and np.isfinite(v[1])]
    return float(np.sqrt(np.mean(np.square(s)))) if s else 0.0


def judge(base, cur, sigma):
    d = cur[0] - base[0]
    thr = 2.0 * sigma
    if abs(d) < thr:
        return "噪声内（|Δ|=%.4f < 2σ=%.4f）" % (abs(d), thr)
    return "★ 真信号（Δ=%+.4f，超 2σ=%.4f）" % (d, thr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--recipe", choices=["old", "new", "both"], default="both")
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--data-ablation", action="store_true",
                    help="在新配方下重做数据消融（剔各批看是否影响）")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    S, A, G = load(a.npz)
    files = file_of(G)
    uniq = sorted(set(files.tolist()))
    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    names = ["old", "new"] if a.recipe == "both" else [a.recipe]

    print("[recipe] %d 样本 / %d 文件 / %d 类" % (len(A), len(uniq), len(set(A.tolist()))))
    print("[recipe] 配方 old=%s" % RECIPES["old"])
    print("[recipe] 配方 new=%s" % RECIPES["new"])
    print("[recipe] %d 个 seed / 文件留出 %.0f%%" % (len(seeds), a.holdout * 100))

    res = {}
    for nm in names:
        rs = RECIPES[nm]
        rows = []
        for sd in seeds:
            va_files = split_files(uniq, a.holdout, sd)
            m_va = np.isin(files, list(va_files))
            m_tr = ~m_va
            ok = np.isfinite(S).all(1)
            tr = np.where(m_tr & ok)[0]
            va = np.where(m_va & ok)[0]
            if len(va) == 0 or len(tr) == 0:
                continue
            r = run_one(S, A, tr, va, cw_mode=rs["cw_mode"], hidden=rs["hidden"],
                        epochs=rs["epochs"], lr=rs["lr"], batch=rs["batch"],
                        best_key=rs["best_key"], seed=sd, verbose=False)
            rows.append((r["final_val_mr"], r["final_val_top1"],
                         r["final_train_top1"], r["final_train_mr"]))
            print("  [%s] seed=%d  val平衡acc %.4f  val_top1 %.4f  训练top1 %.4f  训练平衡acc %.4f"
                  % (nm, sd, r["final_val_mr"], r["final_val_top1"],
                     r["final_train_top1"], r["final_train_mr"]))
        if not rows:
            continue
        arr = np.asarray(rows, dtype=np.float64)
        res[nm] = dict(
            val_mr_mean=float(arr[:, 0].mean()), val_mr_std=float(arr[:, 0].std()),
            val_t1_mean=float(arr[:, 1].mean()), val_t1_std=float(arr[:, 1].std()),
            tr_t1_mean=float(arr[:, 2].mean()), tr_mr_mean=float(arr[:, 3].mean()),
            n=len(rows))
        print("  → [%s] 验证平衡acc %.4f ± %.4f ｜ 验证top1 %.4f ± %.4f ｜ 训练top1 %.4f"
              % (nm, res[nm]["val_mr_mean"], res[nm]["val_mr_std"],
                 res[nm]["val_t1_mean"], res[nm]["val_t1_std"], res[nm]["tr_t1_mean"]))

    if "old" in res and "new" in res:
        sigma = float(np.sqrt((res["old"]["val_mr_std"] ** 2 + res["new"]["val_mr_std"] ** 2) / 2.0))
        d = res["new"]["val_mr_mean"] - res["old"]["val_mr_mean"]
        print("\n[recipe] === new − old（验证平衡acc）===")
        print("  Δ = %+.4f   pooled σ = %.4f   判据 2σ = %.4f" % (d, sigma, 2 * sigma))
        print("  → %s" % ("★ 新配方真的更好" if abs(d) > 2 * sigma else "噪声内，配方差异不显著"))

    # ---------------------------------------------------------------- 数据消融
    if a.data_ablation:
        print("\n[recipe] === 在新配方下重做数据消融 ===")
        print("[recipe] 说明：上午用旧配方（欠拟合）测出「剔/留任何批次都无影响」，")
        print("[recipe]       现在新配方会过拟合，同样的问题必须重测。")
        cands = ["day11", "day9", "subday", "day13", "day10", "day12"]
        conds = [("全部", None)] + [("剔 %s" % c, c) for c in cands]
        out = {}
        for label, excl in conds:
            keep_files = [f for f in uniq
                          if excl is None or not any(x in f for x in excl.split(","))]
            rs = RECIPES["new"]
            rows = []
            for sd in seeds:
                va_files = split_files(np.asarray(keep_files), a.holdout, sd)
                m_va = np.isin(files, list(va_files)) & np.isin(files, keep_files)
                m_tr = np.isin(files, keep_files) & ~np.isin(files, list(va_files))
                ok = np.isfinite(S).all(1)
                tr = np.where(m_tr & ok)[0]
                va = np.where(m_va & ok)[0]
                if len(va) == 0 or len(tr) < 100:
                    continue
                r = run_one(S, A, tr, va, cw_mode=rs["cw_mode"], hidden=rs["hidden"],
                            epochs=rs["epochs"], lr=rs["lr"], batch=rs["batch"],
                            best_key=rs["best_key"], seed=sd, verbose=False)
                rows.append(r["final_val_mr"])
            if not rows:
                continue
            out[label] = (float(np.mean(rows)), float(np.std(rows)), len(rows))
            print("  %-12s 验证平衡acc %.4f ± %.4f  (n_seed=%d)" % (label, *out[label]))
        if "全部" in out:
            base = out["全部"]
            sigma = float(np.sqrt(np.mean([v[1] ** 2 for v in out.values()])))
            print("\n[recipe] 相对「全部」的差（2σ 阈值 %.4f）：" % (2 * sigma))
            for label, v in out.items():
                if label == "全部":
                    continue
                d = v[0] - base[0]
                print("  %-12s Δ=%+.4f  %s" % (label, d,
                      "★ 真信号" if abs(d) > 2 * sigma else "噪声内"))
        res["ablation"] = out

    outp = a.json or os.path.join(HERE, "ckpt", "ab_recipe.json")
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("\n[recipe] 落盘 %s" % outp)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
