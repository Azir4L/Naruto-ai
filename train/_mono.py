# -*- coding: utf-8 -*-
"""样本量 → 平衡准确率 的单调性实验（goal 第③项的证据）。

为什么必须按 **groups** 切分：同局相邻帧几乎一样，随机切分会让验证集
几乎是训练集的复制品（本项目实测同一 ckpt 在随机切分 0.918、时间留出 0.660）。

判据（来自 `docs/BC_TEMPORAL_HOLDOUT.md`）：
  · 只用**分组留出**（不是随机），保证验证集是没见过的局
  · 用 **macro recall（平衡准确率）** 而不是 top1 —— 多数类占 46%，
    top1 会被 attack 掩盖
  · 同一个 val 集合跑所有样本量，只变训练集大小
"""
import os
import sys

import numpy as np
import torch
import torch.nn as nn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import train_bc_num as T   # noqa: E402

NPZ = os.path.join(HERE, "..", "data", "bc_atk_all_obs42_v4.npz")
NS = (200, 400, 800, 1200, 1800, 2400)
REPEATS = 3


def balacc(pred, y, k):
    rec = []
    for c in range(k):
        m = y == c
        if m.sum():
            rec.append((pred[m] == c).mean())
    return float(np.mean(rec)) if rec else float("nan")


def one(St, At, bits, k, seed, epochs=250):
    torch.manual_seed(seed)
    np.random.seed(seed)
    net = T.PolicyNet(state_dim=St.shape[1], hidden=256, num_actions=k)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    lossf = nn.CrossEntropyLoss()
    X = torch.from_numpy(St).float()
    Y = torch.from_numpy(At).long()
    n = len(X)
    bs = 64
    for ep in range(epochs):
        perm = torch.randperm(n)
        for i in range(0, n, bs):
            j = perm[i:i + bs]
            opt.zero_grad()
            out = net(X[j])[0]
            loss = lossf(out, Y[j])
            loss.backward()
            opt.step()
    net.eval()
    with torch.no_grad():
        pred = net(torch.from_numpy(X))[0].argmax(1).numpy()
    return (pred == At).mean()


def main(val_ratio=0.2):
    d = np.load(NPZ, allow_pickle=True)
    S = d["states"].astype(np.float32)
    A = d["actions"].astype(np.int64)
    G = d["groups"]
    k = int(A.max()) + 1

    # 按组切分（与 train_bc_num --split-key group 同口径）
    uniq = np.unique(G)
    rng = np.random.default_rng(7)
    rng.shuffle(uniq)
    nval = max(1, int(len(uniq) * val_ratio))
    val_g = set(uniq[-nval:])
    m_val = np.isin(G, list(val_g))
    m_tr = ~m_val
    print("[split] 组 %d → val %d / train %d；样本 val %d / train %d；类别 %d"
          % (len(uniq), nval, len(uniq) - nval,
             int(m_val.sum()), int(m_tr.sum()), k))

    Sva, Ava = S[m_val], A[m_val]
    Str_all, Atr_all = S[m_tr], A[m_tr]

    print("\n=== 样本量 → 平衡准确率（val 固定 %d 条，组切分）===" % len(Sva))
    rows = []
    for n in NS:
        if n > len(Str_all):
            continue
        accs = []
        for r in range(REPEATS):
            rs = np.random.default_rng(100 + r)
            idx = rs.choice(len(Str_all), size=n, replace=False)
            net_pred_acc = None
            # 用同一套训练函数，但只在采样后的子集上训
            St, At = Str_all[idx], Atr_all[idx]
            torch.manual_seed(1000 + r)
            np.random.seed(1000 + r)
            net = T.PolicyNet(state_dim=St.shape[1], hidden=256, num_actions=k)
            opt = torch.optim.Adam(net.parameters(), lr=1e-3)
            lossf = nn.CrossEntropyLoss()
            X = torch.from_numpy(St).float()
            Y = torch.from_numpy(At).long()
            nn_ = len(X)
            for ep in range(250):
                perm = torch.randperm(nn_)
                for i in range(0, nn_, 64):
                    j = perm[i:i + 64]
                    opt.zero_grad()
                    l = lossf(net(X[j])[0], Y[j])
                    l.backward()
                    opt.step()
            net.eval()
            with torch.no_grad():
                pva = net(torch.from_numpy(Sva).float())[0].argmax(1).numpy()
            accs.append(balacc(pva, Ava, k))
        m = float(np.mean(accs))
        s = float(np.std(accs))
        rows.append((n, m, s))
        print("  n=%-5d  balacc %.4f ± %.4f   %s"
              % (n, m, s, " ".join("%.3f" % x for x in accs)))

    print("\n=== 单调性判据 ===")
    mono = all(rows[i][1] <= rows[i + 1][1] + 0.02 for i in range(len(rows) - 1))
    print("  逐档非降（容差 0.02）:", "通过" if mono else "未通过")
    if len(rows) >= 2:
        print("  最小 → 最大：%.4f → %.4f（Δ %.4f）"
              % (rows[0][1], rows[-1][1], rows[-1][1] - rows[0][1]))


if __name__ == "__main__":
    main()
