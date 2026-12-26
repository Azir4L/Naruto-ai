"""受控 A/B：同一验证集下，训练集加不加「脏批次」到底差多少。

为什么需要这个脚本：之前所有「加/不加某批」的比较都用 np.random.permutation
按帧切分，而验证集里的样本有 48.9% 能在训练集找到距离 <0.02 的邻居（相邻帧
泄漏），所以任何比较都被泄漏噪声淹没。

本脚本固定两件事：
  1. 验证集 = 从**干净分组**里按 seed 抽 val-split 比例，A/B 共用同一批。
  2. 模型/优化器/epoch/seed 全同，唯一变量 = 训练集是否并入脏分组。

用法：
  py ab_dirty.py --npz ../data/bc_all_g_obs34.npz --dirty day11,day9,subday
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from train_ppo import NUM_ACTIONS  # noqa: E402
import train_bc_num as BC  # noqa: E402


def fit(S, A, tr, va, epochs, seed, hidden, lr, batch):
    import torch
    import torch.nn.functional as F
    from train_ppo import PolicyNet

    torch.manual_seed(seed)
    np.random.seed(seed)
    net = PolicyNet(state_dim=S.shape[1], hidden=hidden)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    cw = BC.class_weights(A[tr])
    S_t = torch.from_numpy(S)
    A_t = torch.from_numpy(A)
    best_ce, best_state = 1e9, None
    for _ in range(epochs):
        net.train()
        perm = np.random.permutation(tr)
        for s in range(0, len(perm), batch):
            b = perm[s:s + batch]
            if len(b) < 2:
                continue
            logits, _ = net(S_t[b])
            loss = F.cross_entropy(logits, A_t[b], weight=cw)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5)
            opt.step()
        sched.step()
        net.eval()
        with torch.no_grad():
            logits, _ = net(S_t[va])
            ce = float(F.cross_entropy(logits, A_t[va]).item())
        if ce < best_ce:
            best_ce, best_state = ce, {k: v.detach().clone() for k, v in net.state_dict().items()}
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    with torch.no_grad():
        logits, _ = net(S_t[va])
        pred = logits.argmax(1).numpy()
    y = A[va]
    classes = sorted(set(y.tolist()))
    rec = [float((pred[y == c] == c).mean()) for c in classes]
    return best_ce, float((pred == y).mean()), float(np.mean(rec)), classes, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--dirty", default="day11,day9,subday",
                    help="逗号分隔的分组文件名子串，匹配到即视为脏批次")
    ap.add_argument("--val-split", type=float, default=0.20)
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch", type=int, default=64)
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    files = np.array([str(x).split("#")[0] for x in G])

    pats = [p for p in a.dirty.split(",") if p]
    is_dirty = np.array([any(p in f for p in pats) for f in files])
    uniq = np.array(sorted(set(G[~is_dirty].tolist())))
    rng = np.random.RandomState(a.seed)
    rng.shuffle(uniq)
    n_val = max(1, int(round(len(uniq) * a.val_split)))
    val_g = set(uniq[:n_val].tolist())

    va = np.array([i for i, g in enumerate(G) if g in val_g], dtype=np.int64)
    tr_clean = np.array([i for i, g in enumerate(G) if g not in val_g and not is_dirty[i]], dtype=np.int64)
    tr_all = np.array([i for i, g in enumerate(G) if g not in val_g], dtype=np.int64)

    print("[ab] 脏分组文件 %d 个 / 干净文件 %d 个"
          % (len(set(files[is_dirty].tolist())), len(set(files[~is_dirty].tolist()))))
    print("[ab] 同一验证集：%d 组 / %d 样本（A/B 共用）" % (len(val_g), len(va)))
    print("[ab] A 训练集 = 干净 %d 样本；B 训练集 = 干净 + 脏 %d 样本（多 %d）"
          % (len(tr_clean), len(tr_all), len(tr_all) - len(tr_clean)))

    out = {}
    for name, tr in (("A 干净", tr_clean), ("B 加脏", tr_all)):
        ce, top1, bal, classes, rec = fit(S, A, tr, va, a.epochs, a.seed,
                                         a.hidden, a.lr, a.batch)
        out[name] = (ce, top1, bal, classes, rec)
        print("\n[ab] %s  train=%d  val_ce=%.4f  top1=%.4f  平衡acc=%.4f"
              % (name, len(tr), ce, top1, bal))
        print("     逐类 recall: %s"
              % ", ".join("%d %.3f(%d)" % (c, r, int((A[va] == c).sum()))
                          for c, r in zip(classes, rec)))

    ca, ta, ba = out["A 干净"][:3]
    cb, tb, bb = out["B 加脏"][:3]
    print("\n[ab] 差值（B − A）：val_ce %+.4f   top1 %+.4f   平衡acc %+.4f"
          % (cb - ca, tb - ta, bb - ba))
    print("[ab] 结论：%s"
          % ("加脏批次显著有害" if bb < ba - 0.02 else
             ("加脏批次无显著影响" if abs(bb - ba) <= 0.02 else "加脏批次反而更好")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
