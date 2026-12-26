#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""train_bc_fact.py —— 因子化两头训练（移动头 9 类 + 出招头 12 类）。

## 为什么不是扁平 22 类

`build_bc_atk.py` 的口径是「只留攻击帧、22 类扁平」。实测代价：

    可用帧 157,535（obs34 全量），其中移动 146,978 / 出招 10,557
    只留攻击帧 → 用了 6.7% 的数据

更糟的是**任务被定义错了**：真实操作里「往哪走」和「放什么招」是两个
独立的自由度（可以边走边放），压成一个 22 选 1 等于强行规定「走的时候
不能出招」。官方 `pata_ai_anbu_model.tflite` 的四个输出头
`mask_action_ud[3] / mask_action_lr[3] / mask_action_fight[21] / v[1]`
就是这个结构：前进/后退、左/右、出招，三组独立采样。

## 本脚本做的事

在同一份 `bc_fact.npz` 上训练三种模型，全部用**按文件留出**（最严格），
结果直接可比：

    A) flat22   —— 22 类扁平，但**只用攻击帧**（= 旧口径，10,557 样本）
    B) flat22_full —— 22 类扁平，**用全部帧**（157,535 样本，多数类会变成 still）
    C) factored —— 两头：移动 9 类（全部帧）+ 出招 12 类（全部帧，含「无招」）

C 的两个头各自算平衡准确率；出招头额外报「仅出招帧」上的平衡准确率
（这才是和 A 同口径的可比值）。

## 判据（先测噪声底再谈效应，见 docs/DATA_PROTOCOL.md）

同一验证集、N 个 seed、报 mean ± std。差值超过 2σ 才算真信号。

## 用法

    py train/train_bc_fact.py --npz data/bc_fact.npz --seeds 0,1,2,3,4
    py train/train_bc_fact.py --npz data/bc_fact.npz --seeds 0 --epochs 200
"""
import argparse
import collections
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import torch                              # noqa: E402
import torch.nn as nn                     # noqa: E402
import torch.nn.functional as F           # noqa: E402

N_MOVE = 9
N_ATK = 12          # 0 = 无招


# ────────────────────────────────────────────────────────────────
# 切分
# ────────────────────────────────────────────────────────────────
def split_files(G, val_ratio=0.34, seed=0):
    """按文件整组留出（最严格，杜绝相邻帧泄漏）。"""
    files = np.asarray([g.split("#")[0] for g in G])
    uniq = np.array(sorted(set(files.tolist())))
    rng = np.random.RandomState(seed)
    perm = rng.permutation(len(uniq))
    nva = max(1, int(round(len(uniq) * val_ratio)))
    va_files = set(uniq[perm[:nva]].tolist())
    va = np.array([f in va_files for f in files])
    return np.where(~va)[0], np.where(va)[0], len(uniq) - nva, nva


# ────────────────────────────────────────────────────────────────
# 模型
# ────────────────────────────────────────────────────────────────
def trunk(dim, hidden):
    return nn.Sequential(
        nn.Linear(dim, hidden), nn.LayerNorm(hidden), nn.Tanh(),
        nn.Linear(hidden, hidden), nn.LayerNorm(hidden), nn.Tanh(),
    )


class Flat(nn.Module):
    def __init__(self, dim, ncls, hidden=256):
        super().__init__()
        self.t = trunk(dim, hidden)
        self.h = nn.Linear(hidden, ncls)

    def forward(self, x):
        return self.h(self.t(x))


class Factored(nn.Module):
    def __init__(self, dim, hidden=256):
        super().__init__()
        self.t = trunk(dim, hidden)
        self.hm = nn.Linear(hidden, N_MOVE)
        self.ha = nn.Linear(hidden, N_ATK)

    def forward(self, x):
        z = self.t(x)
        return self.hm(z), self.ha(z)


# ────────────────────────────────────────────────────────────────
# 指标
# ────────────────────────────────────────────────────────────────
def macro_recall(y, p, k):
    rs = []
    for c in range(k):
        m = (y == c)
        if m.sum() > 0:
            rs.append(float((p[m] == c).mean()))
    return float(np.mean(rs)), len(rs)


def fit_flat(S, Y, tr, va, ncls, hidden, epochs, lr, batch, seed, dev):
    torch.manual_seed(seed)
    np.random.seed(seed)
    net = Flat(S.shape[1], ncls, hidden).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    St = torch.from_numpy(S).to(dev)
    Yt = torch.from_numpy(Y).to(dev)
    tr_t = torch.from_numpy(tr).to(dev)
    n = len(tr)
    best = (-1.0, None)
    for ep in range(epochs):
        net.train()
        perm = torch.randperm(n, device=dev)
        for i in range(0, n, batch):
            b = tr_t[perm[i:i + batch]]
            opt.zero_grad()
            loss = F.cross_entropy(net(St[b]), Yt[b])
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 0.5)
            opt.step()
        sch.step()
        if (ep + 1) % 10 == 0 or ep == epochs - 1:
            net.eval()
            with torch.no_grad():
                p = net(St[torch.from_numpy(va).to(dev)]).argmax(1).cpu().numpy()
            mr, _ = macro_recall(Y[va], p, ncls)
            if mr > best[0]:
                best = (mr, p)
    net.eval()
    with torch.no_grad():
        p = net(St[torch.from_numpy(va).to(dev)]).argmax(1).cpu().numpy()
    top1 = float((p == Y[va]).mean())
    mr, _ = macro_recall(Y[va], p, ncls)
    return top1, mr, p


def fit_fact(S, M, K, tr, va, hidden, epochs, lr, batch, seed, dev,
             w_atk=1.0, atk_cw=None, move_mask=None):
    """两头训练。

    `atk_cw`：出招头的类权重（长度 N_ATK 的 np 数组）。**必须给**，否则
    93% 的帧是「无招」，CE 会直接塌成常数预测（实测 top1 0.931 但「仅出招帧」
    上只有 0.004 —— 就是全猜 0）。

    `move_mask`：参与移动头 loss 的样本掩码。出招帧的移动是本脚本填的 still，
    不是策略选择（引擎里出招期间不能走），混进 loss 会把移动头教成只会输出
    still。传 `(K==0)` 只学「真正能自由走」的那些帧。
    """
    torch.manual_seed(seed)
    np.random.seed(seed)
    net = Factored(S.shape[1], hidden).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    St = torch.from_numpy(S).to(dev)
    Mt = torch.from_numpy(M).to(dev)
    Kt = torch.from_numpy(K).to(dev)
    tr_t = torch.from_numpy(tr).to(dev)
    va_t = torch.from_numpy(va).to(dev)
    cw = None if atk_cw is None else torch.from_numpy(atk_cw).float().to(dev)
    mm = None if move_mask is None else torch.from_numpy(move_mask).to(dev)
    n = len(tr)
    best = (-1.0, None)
    for ep in range(epochs):
        net.train()
        perm = torch.randperm(n, device=dev)
        for i in range(0, n, batch):
            b = tr_t[perm[i:i + batch]]
            opt.zero_grad()
            lm, la = net(St[b])
            loss_a = F.cross_entropy(la, Kt[b], weight=cw)
            if mm is not None:
                sel = mm[b]
                if sel.sum() > 8:
                    loss_m = F.cross_entropy(lm[sel], Mt[b][sel])
                else:
                    loss_m = lm.sum() * 0.0
            else:
                loss_m = F.cross_entropy(lm, Mt[b])
            loss = loss_m + w_atk * loss_a
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 0.5)
            opt.step()
        sch.step()
        if (ep + 1) % 10 == 0 or ep == epochs - 1:
            net.eval()
            with torch.no_grad():
                lm, la = net(St[va_t])
                pm = lm.argmax(1).cpu().numpy()
                pa = la.argmax(1).cpu().numpy()
            mrm, _ = macro_recall(M[va], pm, N_MOVE)
            mra, _ = macro_recall(K[va], pa, N_ATK)
            score = (mrm + mra) / 2.0
            if score > best[0]:
                best = (score, (pm, pa))
    net.eval()
    with torch.no_grad():
        lm, la = net(St[va_t])
        pm = lm.argmax(1).cpu().numpy()
        pa = la.argmax(1).cpu().numpy()
    return pm, pa, la.cpu()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default="../data/bc_fact.npz")
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--epochs", type=int, default=160)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--val-ratio", type=float, default=0.34)
    ap.add_argument("--json", default="ckpt/bc_fact.json")
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    M = np.asarray(z["move"]).astype(np.int64)
    K = np.asarray(z["attack"]).astype(np.int64)
    G = np.asarray([str(x) for x in z["groups"]])
    atk_frames = K > 0

    print("[fact] %s  样本 %d  维 %d" % (os.path.basename(a.npz), len(S), S.shape[1]))
    print("[fact] 移动帧 %d / 出招帧 %d" % (int((~atk_frames).sum()), int(atk_frames.sum())))

    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    res = {"flat_atk": [], "flat_full": [], "fact_move": [], "fact_atk_all": [],
           "fact_atk_only": [], "fact_atk_cond": []}
    t0 = time.time()

    for sd in seeds:
        tr, va, ntr, nva = split_files(G, a.val_ratio, sd)
        if sd == seeds[0]:
            print("[fact] 文件留出：训练文件 %d / 验证文件 %d；样本 train %d / val %d"
                  % (ntr, nva, len(tr), len(va)))
            va_atk = va[atk_frames[va]]
            print("[fact] 验证集里出招帧 %d（flat_atk 的可比口径）" % len(va_atk))

        # A) 旧口径：只用攻击帧的 22 类扁平（把 9..21 映射成 0..10）
        trA = tr[atk_frames[tr]]
        vaA = va[atk_frames[va]]
        # K 里存的是 ATK_IDX（1..11，0=无招），所以 A 口径要把 1..11 映射回 0..10
        clsA = np.arange(1, N_ATK, dtype=np.int64)      # 11 类：1..11
        remap = {int(v): i for i, v in enumerate(clsA.tolist())}
        KA = np.zeros(len(K), dtype=np.int64)
        KA[atk_frames] = np.array([remap[int(k)] for k in K[atk_frames].tolist()],
                                  dtype=np.int64)
        t1, m1, _ = fit_flat(S, KA, trA, vaA, len(clsA), a.hidden, a.epochs,
                             a.lr, a.batch, sd, dev)
        res["flat_atk"].append((t1, m1))

        # B) 全帧 22 类扁平（移动 0..8 直接当 0..8，出招帧映射到 9..19）
        clsB = list(range(9)) + [9 + i for i in range(len(clsA))]
        remapB = {int(v): 9 + i for i, v in enumerate(clsA.tolist())}
        KB = np.array([int(m) if k == 0 else remapB[int(k)]
                       for m, k in zip(M.tolist(), K.tolist())], dtype=np.int64)
        t2, m2, _ = fit_flat(S, KB, tr, va, len(clsB), a.hidden, a.epochs,
                             a.lr, a.batch, sd, dev)
        res["flat_full"].append((t2, m2))

        # C) 因子化两头
        # 出招头类权重（sqrt 逆频率，只在有数据的类上归一到均值 1）
        cnt = np.bincount(K[tr], minlength=N_ATK).astype(np.float64)
        wA = np.ones(N_ATK, dtype=np.float64)
        seen = cnt > 0
        wA[seen] = 1.0 / np.sqrt(cnt[seen])
        wA[seen] *= (seen.sum() / wA[seen].sum())
        # 移动头只在「本帧没出招」的样本上学（出招帧的 move 是填的 still）
        mover = (K == 0)
        pm, pa, _last_la = fit_fact(S, M, K, tr, va, a.hidden, a.epochs, a.lr,
                                    a.batch, sd, dev, atk_cw=wA, move_mask=mover)
        mrm, _ = macro_recall(M[va], pm, N_MOVE)
        mra_all, _ = macro_recall(K[va], pa, N_ATK)
        # 仅出招帧（与 A 同口径）
        sel = K[va] > 0
        mra_only, _ = macro_recall(K[va][sel], pa[sel], N_ATK)
        # ★ 条件口径（部署时的真实用法）：已经决定要出招，问「出哪一招」。
        # 在 1..N_ATK-1 上重新 argmax，与 A 的 11 类标签空间完全对齐。
        logit_cond = _last_la[sel][:, 1:] if _last_la is not None else None
        if logit_cond is not None:
            pc = (logit_cond.argmax(1) + 1).cpu().numpy() \
                if hasattr(logit_cond, "cpu") else (logit_cond.argmax(1) + 1)
            mrc, _ = macro_recall(K[va][sel], pc, N_ATK)
            topc = float((pc == K[va][sel]).mean())
        else:
            mrc, topc = float("nan"), float("nan")
        res["fact_atk_cond"].append((topc, mrc))
        top_m = float((pm == M[va]).mean())
        # ★ 移动头只在「真正可自由走」的帧上评估（出招帧的 move 是填的 still）
        selm = ~sel
        mrm_mv, _ = macro_recall(M[va][selm], pm[selm], N_MOVE)
        top_mv = float((pm[selm] == M[va][selm]).mean())
        res["fact_move"].append((top_mv, mrm_mv))
        res["fact_atk_all"].append((float((pa == K[va]).mean()), mra_all))
        res["fact_atk_only"].append((float((pa[sel] == K[va][sel]).mean()), mra_only))
        print("  seed=%d  A flat_atk %.3f/%.3f  B flat_full %.3f/%.3f  "
              "C move %.3f/%.3f  C atk(all) %.3f/%.3f  C atk(only) %.3f/%.3f"
              % (sd, t1, m1, t2, m2, top_m, mrm,
                 res["fact_atk_all"][-1][0], mra_all,
                 res["fact_atk_only"][-1][0], mra_only))

    def show(tag, arr):
        t = np.array([x[0] for x in arr])
        m = np.array([x[1] for x in arr])
        print("  %-16s top1 %.4f±%.4f   平衡acc %.4f±%.4f"
              % (tag, t.mean(), t.std(), m.mean(), m.std()))
        return {"top1": round(float(t.mean()), 4), "top1_std": round(float(t.std()), 4),
                "balacc": round(float(m.mean()), 4), "balacc_std": round(float(m.std()), 4)}

    print("\n[fact] %d 个 seed 汇总（%.0fs）" % (len(seeds), time.time() - t0))
    out = {k: show(k, v) for k, v in res.items()}
    print("\n[fact] 基线：flat_atk 多数类 %.4f / 1/K %.4f ；因子化出招头在「仅出招帧」上的 1/K = %.4f"
          % (float(np.bincount(KB[va]).max()) / len(va), 1.0 / len(clsA),
             1.0 / int(len(np.unique(K[va][K[va] > 0])))))
    mv_base = float(np.bincount(M[va][~atk_frames[va]]).max()) / float((~atk_frames[va]).sum())
    print("[fact] 移动头多数类基线（仅在可自由走的帧上）= %.4f" % mv_base)
    print("[fact] Δ(C 出招头条件口径 − A flat_atk) 平衡acc = %+.4f  top1 = %+.4f"
          % (out["fact_atk_cond"]["balacc"] - out["flat_atk"]["balacc"],
             out["fact_atk_cond"]["top1"] - out["flat_atk"]["top1"]))

    p = os.path.join(HERE, a.json)
    os.makedirs(os.path.dirname(p) or HERE, exist_ok=True)
    import json as J
    J.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[save] %s" % p)


ATK_CLASS_LIST = [9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 21]

if __name__ == "__main__":
    main()
