#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
act_hist_audit.py —— 「动作历史」能不能当合法观测维度

动机
----
`train/layer_eval.py` 测出最弱的四类全是「时机相关」动作：

    19 c2a    0.141(71)      11 skill2 0.312(157)
    17 c1a    0.364(88)      16 scroll 0.385(78)

它们要求的不是更准的位置，而是「我自己的技能前摇走到第几帧了」。
而这件事**在下发动作的那一刻就已知**——不是未来信息，不构成泄漏
（对比 `lag` 字段：它是动作结算后才写的，`hidden_audit.py` 判它是泄漏）。

本脚本量化四组候选维度的增量（用 kNN(k=1) 一致率，和 `ceiling.py` 同口径）：

    base       obs34
    +prev      上一拍动作编号
    +gap       距上一拍「非 still」动作过了几拍
    +kind      上一拍动作的类别（move/still/skill/combo/item）
    +recent    最近 3 拍内有没有「掉血」（= 我在硬直/被连）
    +all       全部

判据：某组增量 >= +0.03 且跨文件留出稳定，才值得进 obs。
`lag` 同时被算出来当**泄漏参照**（它必然给高增益，但不可用）。

用法
----
    py train/act_hist_audit.py --glob "../.cap/teach-1107-*.jsonl" --ks 1
    py train/act_hist_audit.py --glob "../.cap/teach-*.jsonl" --val-files 11
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

MOVE = set(range(0, 9))          # 0-7 方向 + 8 still
SKILL = {9, 10, 11, 12, 13, 14}
COMBO = {17, 18, 19, 20, 21}
ITEM = {15, 16}


def load_rows(pattern):
    """按文件分组读 (file, rows)。"""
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


def build(files, dim=34, only_attack=False):
    """返回 S, A, G, 以及各组附加特征的矩阵。"""
    S, A, G = [], [], []
    F_prev, F_gap, F_kind, F_recent, F_lag = [], [], [], [], []
    for fname, rows in files:
        ep = None
        last_act = 8
        gap = 99
        prev_hp = None
        hist_hp = []
        for r in rows:
            o = r.get("obs34") if dim == 34 else r.get("obs")
            if not o or len(o) < dim:
                o = r.get("obs")
            if not o or len(o) < 24:
                continue
            v = list(o[:dim]) if len(o) >= dim else list(o) + [0.0] * (dim - len(o))
            if any(x is None or (isinstance(x, float) and not np.isfinite(x)) for x in v):
                continue
            act = int(r.get("action", -1))
            if act < 0 or act > 21:
                continue
            # only_attack：与 build_bc_atk.py 同口径（只留 9..21，排除 15 通灵）
            if only_attack and not (9 <= act <= 21 and act != 15):
                # 但历史特征仍要推进，否则 prev/gap 会失真
                if act not in MOVE:
                    gap = 0
                    last_act = act
                else:
                    gap = min(gap + 1, 99)
                    if act != 8:
                        last_act = act
                hp = r.get("hp_s")
                hist_hp.append(float(hp) if hp is not None else np.nan)
                continue
            S.append(v)
            A.append(act)
            G.append("%s#%s" % (fname, r.get("ep", 0)))

            # prev：上一拍动作
            F_prev.append(last_act / 21.0)
            # gap：距上一拍攻击/技能动作多少拍（封顶 20）
            F_gap.append(min(gap, 20) / 20.0)
            # kind：上一拍动作类别
            k = 0
            if last_act in SKILL:
                k = 1
            elif last_act in COMBO:
                k = 2
            elif last_act in ITEM:
                k = 3
            elif last_act == 8:
                k = 4
            F_kind.append(k / 4.0)
            # recent：最近 3 拍里我方血量掉过吗（= 我正在挨打/硬直）
            hp = r.get("hp_s")
            hist_hp.append(float(hp) if hp is not None else np.nan)
            hit3 = 0.0
            if len(hist_hp) >= 2:
                tail = hist_hp[-4:]
                for i in range(1, len(tail)):
                    if np.isfinite(tail[i]) and np.isfinite(tail[i - 1]):
                        if tail[i] < tail[i - 1] - 1e-6:
                            hit3 = 1.0
                            break
            F_recent.append(hit3)
            # lag（泄漏参照）
            lg = r.get("lag")
            F_lag.append(0.0 if lg is None else min(float(lg), 34) / 34.0)

            if act not in MOVE:
                gap = 0
                last_act = act
            else:
                gap = min(gap + 1, 99)
                if act != 8:
                    last_act = act
    return (np.asarray(S, dtype=np.float32), np.asarray(A, dtype=np.int64),
            np.asarray(G), dict(prev=np.asarray(F_prev, np.float32),
                                gap=np.asarray(F_gap, np.float32),
                                kind=np.asarray(F_kind, np.float32),
                                recent=np.asarray(F_recent, np.float32),
                                lag=np.asarray(F_lag, np.float32)))


def knn1(Xtr, ytr, Xva, yva):
    """k=1 最近邻一致率（标准化 + 分块）。"""
    mu = Xtr.mean(0)
    sd = Xtr.std(0)
    sd[sd < 1e-8] = 1.0
    A = (Xtr - mu) / sd
    B = (Xva - mu) / sd
    na = (A * A).sum(1)
    nb = (B * B).sum(1)
    pred = np.empty(len(B), dtype=ytr.dtype)
    CH = 512
    for i in range(0, len(B), CH):
        blk = B[i:i + CH]
        d = na[None, :] - 2.0 * blk.dot(A.T) + nb[i:i + CH, None]
        pred[i:i + CH] = ytr[d.argmin(1)]
    return float((pred == yva).mean()), pred


def macro_rec(pred, y, n=22):
    rs = []
    for c in range(n):
        m = (y == c)
        if m.sum() == 0:
            continue
        rs.append(float((pred[m] == c).mean()))
    return float(np.mean(rs)) if rs else float("nan")


def split_files(G, val_frac, seed=0):
    uf = sorted(set(g.split("#")[0] for g in G))
    rng = np.random.RandomState(seed)
    idx = rng.permutation(len(uf))
    nv = max(1, int(round(len(uf) * val_frac)))
    va = set(uf[i] for i in idx[:nv])
    m = np.array([g.split("#")[0] in va for g in G])
    return np.nonzero(~m)[0], np.nonzero(m)[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="../.cap/teach-1107-*.jsonl")
    ap.add_argument("--val-frac", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dim", type=int, default=34)
    ap.add_argument("--only-attack", action="store_true", help="只留 9..21（排除 15），与 build_bc_atk 同口径")
    a = ap.parse_args()

    files = load_rows(a.glob)
    if not files:
        raise SystemExit("没读到文件：%s" % a.glob)
    S, A, G, F = build(files, a.dim, a.only_attack)
    tr, va = split_files(G, a.val_frac, a.seed)
    cls, cnt = np.unique(A, return_counts=True)
    print("[hist] %d 文件 / %d 样本 / %d 类 / 多数类基线 %.4f"
          % (len(files), len(A), len(cls), cnt.max() / float(len(A))))
    print("[hist] 文件留出：train %d / val %d" % (len(tr), len(va)))

    base, p0 = knn1(S[tr], A[tr], S[va], A[va])
    print("\n%-22s %-10s %-10s %s" % ("组合", "top1", "Δ", "平衡acc"))
    print("-" * 56)
    rows = [("base (obs%d)" % a.dim, base, macro_rec(p0, A[va]))]
    for name in ("prev", "gap", "kind", "recent", "lag"):
        X = np.hstack([S, F[name][:, None]])
        acc, p = knn1(X[tr], A[tr], X[va], A[va])
        rows.append(("+ " + name, acc, macro_rec(p, A[va])))
    X = np.hstack([S] + [F[n][:, None] for n in ("prev", "gap", "kind", "recent")])
    acc, p = knn1(X[tr], A[tr], X[va], A[va])
    rows.append(("+ all(4 合法)", acc, macro_rec(p, A[va])))
    X = np.hstack([S, F["lag"][:, None]])
    acc, p = knn1(X[tr], A[tr], X[va], A[va])
    rows.append(("+ lag (泄漏参照)", acc, macro_rec(p, A[va])))

    for nm, acc, mr in rows:
        print("%-22s %-10.4f %-+10.4f %.4f" % (nm, acc, acc - base, mr))

    print("\n[hist] 判据：Δ >= +0.03 才值得进 obs；lag 行用于确认脚本本身灵敏。")
    best = max(rows[1:], key=lambda t: t[1])
    print("[hist] 最佳合法组合：%s  Δ=%+.4f" % (best[0], best[1] - base))

    outp = os.path.join(ROOT, "models", "act_hist_audit.json")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"n": int(len(A)), "base": base,
                   "rows": [{"name": n, "top1": acc, "macro": mr} for n, acc, mr in rows]},
                  f, ensure_ascii=False, indent=1)
    print("[hist] 落盘 %s" % outp)


if __name__ == "__main__":
    main()
