#!/usr/bin/env python
"""
train_bc.py —— 行为克隆（先把「能打」这件事学会）

流程：
  1. 用 recorder.py 录一批示范（人可以手动打，也可以用脚本打）
  2. py train_bc.py --data data/demos --epochs 40 --out ckpt/bc.pt
  3. py export_onnx.py --ckpt ckpt/bc.pt --out models/bc.onnx

损失：
  CE(policy) + 0.5*MSE(value) + 0.2*MSE(aux)

类别极不平衡（普攻远多于技能），用 class weight 平衡。
"""
import argparse
import os
import time

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from dataset import DemoDataset
from model import NrtPolicy, count_params
from dataset import NUM_ACTIONS


class Wrap(Dataset):
    def __init__(self, ds):
        self.ds = ds

    def __len__(self):
        return len(self.ds)

    def __getitem__(self, i):
        img, num, act = self.ds[i]
        return (torch.from_numpy(img.copy()),
                torch.from_numpy(num.copy()),
                torch.tensor(act, dtype=torch.long))


def class_weights(actions, n=NUM_ACTIONS):
    cnt = np.bincount(actions, minlength=n).astype(np.float64)
    cnt = np.maximum(cnt, 1.0)
    w = 1.0 / cnt
    w = w / w.sum() * n
    return torch.tensor(w, dtype=torch.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/demos")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--out", default="ckpt/bc.pt")
    ap.add_argument("--val-split", type=float, default=0.15)
    ap.add_argument("--width", type=int, default=32)
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    ds = DemoDataset(args.data, augment=True)
    n = len(ds)
    n_val = max(1, int(n * args.val_split))
    idx = np.random.permutation(n)
    tr_idx, va_idx = idx[n_val:], idx[:n_val]

    from torch.utils.data import Subset
    tr = DataLoader(Subset(Wrap(ds), tr_idx), batch_size=args.batch, shuffle=True, drop_last=True)
    va = DataLoader(Subset(Wrap(ds), va_idx), batch_size=args.batch, shuffle=False)

    print(f"train={len(tr_idx)}  val={len(va_idx)}")
    print(f"class dist: {ds.stats()}")

    model = NrtPolicy(width=args.width)
    print(f"params: {count_params(model):,}")
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)

    cw = class_weights(ds.actions[tr_idx])
    best = 0.0
    for ep in range(1, args.epochs + 1):
        model.train()
        tl, tn = 0.0, 0
        t0 = time.time()
        for img, num, act in tr:
            pi, v, aux = model(img, num)
            loss_pi = F.cross_entropy(pi, act, weight=cw)
            # value 目标：用「本回合后续是否造成伤害」简化代理，这里先不算（放 RL 阶段）
            loss = loss_pi
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            opt.step()
            tl += float(loss) * len(act)
            tn += len(act)
        sched.step()

        model.eval()
        correct = total = 0
        vloss = 0.0
        with torch.no_grad():
            for img, num, act in va:
                pi, v, aux = model(img, num)
                vloss += float(F.cross_entropy(pi, act, reduction="sum"))
                correct += int((pi.argmax(1) == act).sum())
                total += len(act)
        acc = correct / max(1, total)
        print(f"ep{ep:3d}  train_loss={tl/max(1,tn):.4f}  val_ce={vloss/max(1,total):.4f}  "
              f"val_acc={acc:.3f}  {time.time()-t0:.1f}s")

        if acc > best:
            best = acc
            torch.save({"model": model.state_dict(),
                        "width": args.width,
                        "num_mean": ds.num_mean,
                        "num_std": ds.num_std,
                        "acc": acc}, args.out)
            print(f"  → saved (best acc {best:.3f})")

    print(f"done. best val_acc={best:.3f}  ckpt={args.out}")


if __name__ == "__main__":
    main()
