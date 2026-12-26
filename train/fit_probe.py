#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fit_probe.py —— 「到底能不能拟合」的受控实验

背景
----
`train/layer_eval.py` 测出决定性事实（2026-11-07）：

    ckpt/bc_file_obs34.pt  训练集 top1 只有 0.7003
    近邻档（占 47.7%）model 0.7141 ／ kNN 0.9968   ← 差 -0.28
    离群档（占 52.3%）model 0.4910 ／ kNN 0.4261   ← 反而 +0.065

训练集都没记住 = **欠拟合**，不是过拟合、也不是「obs34 表示饱和」。
本脚本固定**同一份数据、同一切分、同一验证集**，只换训练配方，看
**训练集 top1 能否推到 0.95+**。

如果推得上去 → 之前所有「表示天花板 0.56」的结论都是优化问题冒充
表示问题，天花板必须重测。如果推不上去 → 才轮到「观测维度不够」。

配方维度
--------
--cw      none / inv / sqrt   逆频率类权重（原版是 inv）
--hidden  128 / 256 / 512
--epochs  40 / 140 / 400
--lr      1e-3 / 3e-3
--best    ce / acc            选最佳 ckpt 的判据（按加权 ce 选是原版的行为）

用法
----
    py train/fit_probe.py --npz data/bc_all_g_obs34.npz --split-key file \
        --grid

    # 单条件
    py train/fit_probe.py --npz data/bc_all_g_obs34.npz --split-key file \
        --cw none --hidden 256 --epochs 400
"""
import argparse
import itertools
import json
import os
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from train_ppo import PolicyNet, NUM_ACTIONS          # noqa: E402
from train_bc_num import load_npz, split_by_group      # noqa: E402


# ---------------------------------------------------------------- 类权重

def make_cw(actions, mode, n=NUM_ACTIONS):
    """mode: none / inv / sqrt"""
    if mode == "none":
        return None
    cnt = np.bincount(actions.astype(np.int64), minlength=n).astype(np.float64)
    seen = cnt > 0
    w = np.zeros(n, dtype=np.float64)
    if mode == "inv":
        w[seen] = 1.0 / cnt[seen]
    elif mode == "sqrt":
        w[seen] = 1.0 / np.sqrt(cnt[seen])
    else:
        raise SystemExit("未知 --cw %s" % mode)
    # 归一到「有数据的类平均权重 = 1」，避免整体尺度影响 lr 的有效值
    w[seen] /= w[seen].mean()
    return torch.tensor(w, dtype=torch.float32)


def macro_recall(pred, y, n=NUM_ACTIONS):
    """平衡准确率（有样本的类各自 recall 的算术平均）。"""
    rs = []
    for c in range(n):
        m = (y == c)
        if m.sum() == 0:
            continue
        rs.append(float((pred[m] == c).mean()))
    return float(np.mean(rs)) if rs else float("nan"), len(rs)


# ---------------------------------------------------------------- 单次训练

def run_one(S, A, tr, va, cw_mode, hidden, epochs, lr, batch, best_key, seed,
            verbose=True):
    torch.manual_seed(seed)
    np.random.seed(seed)
    torch.backends.cudnn.deterministic = True

    in_dim = int(S.shape[1])
    net = PolicyNet(state_dim=in_dim, hidden=hidden)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    cw = make_cw(A[tr], cw_mode)

    S_t = torch.from_numpy(S)
    A_t = torch.from_numpy(A)

    def score(idx):
        net.eval()
        with torch.no_grad():
            lg, _ = net(S_t[idx])
        pred = lg.argmax(1).numpy()
        y = A_t[idx].numpy()
        ce = float(F.cross_entropy(lg, A_t[idx]).item())
        top1 = float((pred == y).mean())
        mr, k = macro_recall(pred, y)
        return ce, top1, mr, k

    best = None          # (score, epoch, state)
    t0 = time.time()
    for ep in range(1, epochs + 1):
        net.train()
        perm = np.random.permutation(tr)
        for s in range(0, len(perm), batch):
            b = perm[s:s + batch]
            if len(b) < 2:
                continue
            lg, _ = net(S_t[b])
            loss = F.cross_entropy(lg, A_t[b], weight=cw)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
            opt.step()
        sched.step()

        if ep % max(1, epochs // 8) == 0 or ep == epochs:
            ce, top1, mr, k = score(va)
            key = ce if best_key == "ce" else -mr
            if best is None or key < best[0]:
                best = (key, ep, {kk: vv.clone() for kk, vv in net.state_dict().items()})
            if verbose:
                print("    ep%4d  val_ce=%.4f  val_top1=%.4f  平衡acc=%.4f"
                      % (ep, ce, top1, mr))

    # ★ 关键：先量「最后一拍」的真实拟合度，再加载 best_state 量一次。
    #   原版只报 best_state 的数字，而 best 是按 val_ce 选的 —— val_ce 会在
    #   模型越来越自信时单调上升（本次 ep50 的 ce 最低但 top1 只有 0.59），
    #   于是「训练集 top1」量到的其实是第 50 拍的模型，严重低估容量。
    fce, ftop1, fmr, fk = score(va)
    ftce, fttop1, ftmr, ftk = score(tr)
    if best is not None:
        net.load_state_dict(best[2])
    vce, vtop1, vmr, vk = score(va)
    tce, ttop1, tmr, tk = score(tr)
    return dict(cw=cw_mode, hidden=hidden, epochs=epochs, lr=lr, best_key=best_key,
                best_ep=(best[1] if best else -1),
                train_top1=ttop1, train_mr=tmr,          # best_state 上的
                final_train_top1=fttop1, final_train_mr=ftmr,   # 最后一拍上的
                final_val_top1=ftop1, final_val_mr=fmr, final_val_ce=fce,
                val_ce=vce, val_top1=vtop1, val_mr=vmr,
                secs=round(time.time() - t0, 1))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--split-key", choices=["group", "file"], default="file")
    ap.add_argument("--val-split", type=float, default=0.34)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--cw", default="", help="none / inv / sqrt（逗号可多值）")
    ap.add_argument("--hidden", default="", help="逗号可多值")
    ap.add_argument("--epochs", default="", help="逗号可多值")
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--best", default="", help="ce / acc（逗号可多值）")
    ap.add_argument("--grid", action="store_true", help="跑预设网格")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    S, A, usable, groups = load_npz(a.npz)
    if usable is not None:
        S, A = S[usable], A[usable]
        groups = groups[usable] if groups is not None else None

    n = len(A)
    tr, va = split_by_group(groups, a.val_split, seed=a.seed, key=a.split_key)
    if tr is None:
        idx = np.random.permutation(n)
        nv = max(1, int(n * a.val_split))
        va, tr = idx[:nv], idx[nv:]

    cls, cnt = np.unique(A, return_counts=True)
    print("[fit] %s：train %d / val %d ；%d 类；切分 %s；多数类基线 %.4f"
          % (os.path.basename(a.npz), len(tr), len(va), len(cls),
             a.split_key, cnt.max() / float(n)))
    print("[fit] 类分布 %s" % dict(zip(cls.tolist(), cnt.tolist())))

    if a.grid:
        combos = [
            ("inv", 128, 140, "ce"),      # 原版配方（基线）
            ("none", 128, 140, "ce"),
            ("sqrt", 128, 140, "ce"),
            ("none", 256, 400, "ce"),
            ("sqrt", 256, 400, "ce"),
            ("none", 512, 400, "ce"),
            ("none", 256, 400, "acc"),
        ]
    else:
        cws = [x for x in a.cw.split(",") if x] or ["inv"]
        hids = [int(x) for x in a.hidden.split(",") if x] or [128]
        eps = [int(x) for x in a.epochs.split(",") if x] or [140]
        bks = [x for x in a.best.split(",") if x] or ["ce"]
        combos = list(itertools.product(cws, hids, eps, bks))

    rows = []
    for i, (cwm, hid, ep, bk) in enumerate(combos, 1):
        print("\n[fit] ===== %d/%d  cw=%s hidden=%d epochs=%d best=%s ====="
              % (i, len(combos), cwm, hid, ep, bk))
        r = run_one(S, A, tr, va, cwm, hid, ep, a.lr, a.batch, bk, a.seed)
        rows.append(r)
        print("    → 训练集 top1 %.4f（平衡acc %.4f）｜验证 top1 %.4f 平衡acc %.4f ｜%.1fs"
              % (r["train_top1"], r["train_mr"], r["val_top1"], r["val_mr"], r["secs"]))

    # ---------------------------------------------------------- 汇总
    print("\n" + "=" * 96)
    print("%-6s %-7s %-7s %-5s %-11s %-11s %-11s %-8s"
          % ("cw", "hidden", "epochs", "best", "训练top1", "训练平衡acc", "验证平衡acc", "验证top1"))
    print("-" * 96)
    for r in sorted(rows, key=lambda x: -x["val_mr"]):
        print("%-6s %-7d %-7d %-5s %-11.4f %-11.4f %-11.4f %-8.4f"
              % (r["cw"], r["hidden"], r["epochs"], r["best_key"],
                 r["train_top1"], r["train_mr"], r["val_mr"], r["val_top1"]))
    best = max(rows, key=lambda x: x["train_top1"])
    print("-" * 96)
    print("★ 训练集 top1 最高：cw=%s hidden=%d epochs=%d → %.4f"
          % (best["cw"], best["hidden"], best["epochs"], best["train_top1"]))
    if best["train_top1"] >= 0.95:
        print("★ 判定：**可以拟合**。之前的「表示天花板 0.56」是优化问题，不是观测维度不足。")
    elif best["train_top1"] >= 0.85:
        print("★ 判定：**部分可拟合**（0.85~0.95）。配方仍有约束，先调配方再加维度。")
    else:
        print("★ 判定：**拟合不上去**（<0.85）。这时才轮到怀疑观测维度/标签噪声。")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        print("[fit] 落盘 %s" % a.json)


if __name__ == "__main__":
    main()
