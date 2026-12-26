#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
facing_knn.py —— 朝向特征进 obs 到底能抬多少？（kNN 口径，与 ceiling.py 完全一致）

`facing_audit.py` 证明了朝向对冲刺招命中率有 +0.19~0.22 的稳定效应，
但那只是「命中率」，不是「决策可分性」。本脚本回答真正的问题：

    把朝向加进 obs34，kNN 的天花板会从 0.5422 抬到多少？

特征设计（全部是决策那刻已知的本体感知，不含未来信息）
------------------------------------------------------
    cos_f  = 朝向·(指向敌方单位向量)        ∈[-1,1]   「我面向他的程度」
    sin_f  = 朝向×(指向敌方单位向量).z      ∈[-1,1]   「左右偏多少」（带符号）
    face_u = 朝向的 u 分量                  ∈[-1,1]
    face_v = 朝向的 v 分量                  ∈[-1,1]

为什么这四个就够：朝向是单位向量，敌方方位也已知（obs 里已有 REL_COS/REL_SIN），
两者合起来完全决定相对夹角，不需要知道世界绝对朝向。

用法
----
    py train/facing_knn.py --npz data/bc_all_g_obs34.npz
    py train/facing_knn.py --glob ".cap/teach-1107-*.jsonl"
"""
import argparse
import collections
import glob
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

from ceiling import macro_recall, knn_predict  # noqa: E402

DIR_UV = {
    0: (0.0, 1.0),
    1: (0.7071, 0.7071),
    2: (1.0, 0.0),
    3: (0.7071, -0.7071),
    4: (0.0, -1.0),
    5: (-0.7071, -0.7071),
    6: (-1.0, 0.0),
    7: (-0.7071, 0.7071),
}
MOVE = set(range(0, 8))
# 与 build_bc_atk.py 同口径：只留 9..21，排除 15（通灵）
def keep(act):
    return 9 <= act <= 21 and act != 15


def uv(p):
    return (float(p[0]), (float(p[1]) + float(p[2])) / math.sqrt(2.0))


def load_rows(pattern):
    out = []
    for p in sorted(glob.glob(pattern)):
        if p.endswith("-reattr.jsonl"):
            continue
        rows = []
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    continue
        if rows:
            out.append((os.path.basename(p), rows))
    return out


def build(files, dim=34):
    """返回 S(obs), F(朝向特征 4 维), A(action), G(group), 以及是否算出的掩码。"""
    S, F, A, G = [], [], [], []
    for fname, rows in files:
        facing = None
        for r in rows:
            act = int(r.get("action", -1))
            if act in MOVE:
                facing = DIR_UV[act]
            if not keep(act):
                continue
            obs = r.get("obs34")
            if obs is None or len(obs) < dim:
                continue
            loc = r.get("loc") or {}
            me, op = loc.get("self"), loc.get("opp")
            if not me or not op or facing is None:
                continue
            try:
                a, b = uv(me), uv(op)
            except Exception:
                continue
            du, dv = b[0] - a[0], b[1] - a[1]
            n = math.hypot(du, dv)
            if n < 1e-6:
                continue
            eu, ev = du / n, dv / n
            fu, fv = facing
            S.append([float(x) for x in obs[:dim]])
            F.append([fu * eu + fv * ev,          # cos_f
                      fu * ev - fv * eu,          # sin_f（叉积 z 分量，带符号）
                      fu, fv])
            A.append(act)
            G.append("%s#%s" % (fname, r.get("ep", 0)))
    return (np.asarray(S, dtype=np.float32), np.asarray(F, dtype=np.float32),
            np.asarray(A, dtype=np.int64), np.asarray(G))


def split_by_file(G, holdout, seed):
    files = np.asarray([g.split("#")[0] for g in G])
    uniq = sorted(set(files.tolist()))
    rng = np.random.RandomState(seed)
    order = rng.permutation(len(uniq))
    n_va = max(1, int(round(len(uniq) * holdout)))
    va = set(uniq[i] for i in order[:n_va])
    m_va = np.isin(files, list(va))
    return ~m_va, m_va, len(uniq) - len(va), len(va)


def evaluate(Xtr, ytr, Xva, yva, k=1):
    pred = knn_predict(Xtr, ytr, Xva, k)
    top1 = float((pred == yva).mean())
    mr, cls, rec = macro_recall(yva, pred)
    return top1, mr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default="")
    ap.add_argument("--glob", default="")
    ap.add_argument("--dim", type=int, default=34)
    ap.add_argument("--holdout", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ks", default="1")
    ap.add_argument("--seeds", default="", help="逗号分隔；给了就做多种子重复，出 mean±std")
    a = ap.parse_args()

    if a.npz:
        # npz 路线没有 loc，无法重建朝向 → 明确拒绝而不是给假数
        print("[fknn] npz 里没有 loc，无法重建朝向。请用 --glob 走原始 jsonl。")
        return 2

    if not a.glob:
        raise SystemExit("必须给 --glob")
    files = load_rows(a.glob)
    if not files:
        raise SystemExit("没读到文件：%s" % a.glob)
    S, F, A, G = build(files, a.dim)
    print("[fknn] %d 文件 / 样本 %d / 类别 %d" % (len(files), len(A), len(set(A.tolist()))))

    ks = [int(x) for x in a.ks.split(",") if x.strip()]
    variants = [
        ("obs34", S),
        ("obs34+朝向2(cos,sin)", np.hstack([S, F[:, :2]])),
        ("obs34+朝向4", np.hstack([S, F])),
    ]

    if a.seeds:
        seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
        print("[fknn] 多种子重复 %d 个 seed（同一特征集，只换文件留出划分）" % len(seeds))
        acc = collections.defaultdict(list)
        for sd in seeds:
            m_tr, m_va, _a, _b = split_by_file(G, a.holdout, sd)
            for name, X in variants:
                ok = np.isfinite(X).all(1)
                Xtr, Xva = X[m_tr & ok], X[m_va & ok]
                ytr, yva = A[m_tr & ok], A[m_va & ok]
                if len(yva) == 0:
                    continue
                for k in ks:
                    t1, mr = evaluate(Xtr, ytr, Xva, yva, k)
                    acc["%s|k%d|top1" % (name, k)].append(t1)
                    acc["%s|k%d|mr" % (name, k)].append(mr)
        print("\n[fknn] %-22s %-4s %-22s %-22s" % ("特征", "k", "top1 mean±std", "平衡acc mean±std"))
        print("  " + "-" * 74)
        for name, _ in variants:
            for k in ks:
                t = acc.get("%s|k%d|top1" % (name, k), [])
                m = acc.get("%s|k%d|mr" % (name, k), [])
                if not t:
                    continue
                print("  %-22s %-4d %.4f ± %.4f        %.4f ± %.4f"
                      % (name, k, np.mean(t), np.std(t), np.mean(m), np.std(m)))
        print("\n[fknn] === 逐 seed 配对差（朝向4 − obs34）===")
        for k in ks:
            b = acc.get("obs34|k%d|mr" % k, [])
            v = acc.get("obs34+朝向4|k%d|mr" % k, [])
            if not b or not v or len(b) != len(v):
                continue
            d = np.asarray(v) - np.asarray(b)
            print("  k=%-2d Δ平衡acc %+.4f ± %.4f  (逐 seed %s)"
                  % (k, d.mean(), d.std(), " ".join("%+.3f" % x for x in d)))
            print("       → %s" % ("★ 真信号（均值为正且超过 1σ）" if d.mean() - d.std() > 0
                                   else "落在噪声内，无法区分"))
        outp = os.path.join(ROOT, "models", "facing_knn_multi.json")
        with open(outp, "w", encoding="utf-8") as f:
            json.dump({"n": int(len(A)), "seeds": seeds,
                       "res": {k: list(map(float, v)) for k, v in acc.items()}},
                      f, ensure_ascii=False, indent=1)
        print("[fknn] 落盘 %s" % outp)
        return 0

    m_tr, m_va, nf_tr, nf_va = split_by_file(G, a.holdout, a.seed)
    print("[fknn] 文件留出：%d 训练文件 / %d 验证文件" % (nf_tr, nf_va))
    print("\n[fknn] %-22s %-8s %-10s %s" % ("特征", "k", "top1", "平衡acc"))
    print("  " + "-" * 52)
    res = {}
    for name, X in variants:
        ok = np.isfinite(X).all(1)
        Xtr, Xva = X[m_tr & ok], X[m_va & ok]
        ytr, yva = A[m_tr & ok], A[m_va & ok]
        if len(yva) == 0:
            continue
        for k in ks:
            t1, mr = evaluate(Xtr, ytr, Xva, yva, k)
            res["%s|k%d" % (name, k)] = (t1, mr)
            print("  %-22s %-8d %-10.4f %.4f" % (name, k, t1, mr))

    base = res.get("obs34|k1")
    if base:
        print("\n[fknn] === 相对 obs34 的增量（k=1）===")
        for name, _ in variants[1:]:
            v = res.get("%s|k%d" % (name, 1))
            if v:
                print("  %-22s Δtop1 %+.4f   Δ平衡acc %+.4f"
                      % (name, v[0] - base[0], v[1] - base[1]))
        # 参考：5-seed 噪声底（bc_all_g_obs34 上测的平衡 acc σ=0.0078~0.0230）
        print("\n[fknn] 判据参考：同数据 5-seed 平衡acc σ≈0.008，Δ 需 > 0.023 才算真信号。")

    outp = os.path.join(ROOT, "models", "facing_knn.json")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"n": int(len(A)), "res": {k: list(v) for k, v in res.items()}},
                  f, ensure_ascii=False, indent=1)
    print("[fknn] 落盘 %s" % outp)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
