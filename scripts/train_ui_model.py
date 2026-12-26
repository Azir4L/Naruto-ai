# -*- coding: utf-8 -*-
"""train_ui_model.py —— 给控制台「训练模型」按钮用的训练脚本。

输入：live_to_npz.py 产出的 npz（默认 data/ui_live35.npz，states 35 维 / 17 动作）。
输出：ckpt/ui_live35.pt + ckpt/ui_live35.pt.meta.json（供 ai_worker / BCActor 使用）。

说明：按 groups 切 85/15 留出；固定 epoch，不做 val 选点；带类别权重以缓解动作长尾。
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRAIN = os.path.join(ROOT, "train")
if TRAIN not in sys.path:
    sys.path.insert(0, TRAIN)

ACTION_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "still",
                "attack", "skill1", "skill2", "skill3", "substitute",
                "extra", "summon", "scroll"]


def balanced_accuracy(y_true, y_pred, n_cls):
    rec = []
    for c in range(n_cls):
        m = (y_true == c)
        if m.sum() > 0:
            rec.append(float((y_pred[m] == c).mean()))
    return float(np.mean(rec)) if rec else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default=os.path.join(ROOT, "data", "ui_live35.npz"))
    ap.add_argument("--out", default=os.path.join(ROOT, "ckpt", "ui_live35.pt"))
    ap.add_argument("--epochs", type=int, default=45)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--val-frac", type=float, default=0.15)
    a = ap.parse_args()

    import torch
    import torch.nn.functional as F
    from train_ppo import PolicyNet

    if not os.path.exists(a.npz):
        raise SystemExit("找不到数据集 %s；先重建训练集" % a.npz)
    db = np.load(a.npz, allow_pickle=True)
    S = np.asarray(db["states"], dtype=np.float32)
    A = np.asarray(db["actions"], dtype=np.int64).ravel()
    G = [str(x) for x in db["groups"].tolist()]
    if len(S) < 20:
        raise SystemExit("样本太少（%d），至少需要 20 个" % len(S))
    in_dim = int(S.shape[1])
    has_ninja = "ninja_vocab" in db.files
    ninja_vocab = [str(x) for x in db["ninja_vocab"].tolist()] if has_ninja else []
    ninja_dim = (len(ninja_vocab) + 1) if has_ninja else 0
    extra_dim = int(db["extra_dim"]) if "extra_dim" in db.files else 0
    scroll_vocab = [str(x) for x in db["scroll_vocab"].tolist()] if "scroll_vocab" in db.files else []
    summon_vocab = [str(x) for x in db["summon_vocab"].tolist()] if "summon_vocab" in db.files else []
    scroll_feat_dim = int(db["scroll_feat_dim"]) if "scroll_feat_dim" in db.files else 6
    summon_feat_dim = int(db["summon_feat_dim"]) if "summon_feat_dim" in db.files else 12
    action_dim = int(db["action_feat_dim"]) if "action_feat_dim" in db.files else 0
    if extra_dim and extra_dim != scroll_feat_dim + summon_feat_dim + len(scroll_vocab) + len(summon_vocab) + 2:
        raise SystemExit("数据集 extra_dim=%d 与词表不一致（scroll=%d summon=%d）"
                         % (extra_dim, len(scroll_vocab), len(summon_vocab)))
    expected_dim = 35 + ninja_dim + extra_dim + action_dim
    if in_dim != expected_dim:
        raise SystemExit("数据集维度 %d，模型需要 %d 维（35 状态%s%s%s）；请重建训练集"
                         % (in_dim, expected_dim, " + %d 忍者身份" % ninja_dim if ninja_dim else "",
                            " + %d 秘卷通灵" % extra_dim if extra_dim else "",
                            " + %d 动作历史" % action_dim if action_dim else ""))
    n_cls = 17
    A = np.clip(A, 0, n_cls - 1)

    uniq = np.array(sorted(set(G)), dtype=object)
    rng = np.random.RandomState(20261214 + a.seed)
    perm = rng.permutation(len(uniq))
    n_val = max(1, int(round(len(uniq) * a.val_frac)))
    if len(uniq) > 1 and n_val >= len(uniq):
        n_val = len(uniq) - 1
    val_groups = set(uniq[perm[:n_val]].tolist())
    va = np.array([i for i, g in enumerate(G) if g in val_groups], dtype=np.int64)
    tr = np.array([i for i, g in enumerate(G) if g not in val_groups], dtype=np.int64)
    if len(tr) < 10 or len(va) < 1:
        raise SystemExit("切分后样本不足：train=%d val=%d groups=%d" % (len(tr), len(va), len(uniq)))

    counts = np.bincount(A[tr], minlength=n_cls).astype(np.float64)
    w = np.where(counts > 0, len(tr) / (n_cls * np.maximum(counts, 1.0)), 0.0)
    w = np.clip(w, 0.15, 6.0)
    cw = torch.tensor(w, dtype=torch.float32)

    torch.manual_seed(a.seed)
    np.random.seed(a.seed)
    sampler = np.random.RandomState(1000 + a.seed)
    net = PolicyNet(state_dim=in_dim, num_actions=n_cls, hidden=a.hidden)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.epochs)
    St, At = torch.from_numpy(S), torch.from_numpy(A)
    t0 = time.time()
    for ep in range(a.epochs):
        net.train()
        order = sampler.permutation(tr)
        for s0 in range(0, len(order), 64):
            b = order[s0:s0 + 64]
            if len(b) < 2:
                continue
            logits, _ = net(St[b])
            loss = F.cross_entropy(logits, At[b], weight=cw)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
            opt.step()
        sch.step()
        if (ep + 1) % 15 == 0 or ep == 0:
            print("[ui_train] epoch %d/%d loss=%.4f" % (ep + 1, a.epochs, float(loss)), flush=True)

    net.eval()
    with torch.no_grad():
        lg, _ = net(St[va])
        pred = lg.argmax(1).cpu().numpy()
    y = A[va]
    bal = balanced_accuracy(y, pred, n_cls)
    acc = float((pred == y).mean())
    cnts = np.bincount(y, minlength=n_cls)
    maj = float(cnts.max() / max(1, len(y)))
    used = [(int(c), int(cnts[c])) for c in range(n_cls) if cnts[c] > 0]
    print("[ui_train] samples=%d train=%d val=%d groups=%d" % (len(S), len(tr), len(va), len(uniq)))
    print("[ui_train] val_acc=%.4f  val_balacc=%.4f  majority=%.4f" % (acc, bal, maj))
    print("[ui_train] val classes: %s" % used)

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    torch.save(net.state_dict(), a.out)
    meta = {
        "file": os.path.basename(a.out), "in_dim": in_dim, "n_cls": n_cls,
        "hidden": a.hidden,
        "obs_ver": "obs35" + ("+ninja_id" if has_ninja else "") + ("+items" if extra_dim else "") + ("+actions" if action_dim else ""),
        "base_dim": 35, "ninja_dim": ninja_dim, "ninja_vocab": ninja_vocab,
        "extra_dim": extra_dim, "scroll_vocab": scroll_vocab, "summon_vocab": summon_vocab,
        "scroll_feat_dim": scroll_feat_dim, "summon_feat_dim": summon_feat_dim,
        "action_feat_dim": action_dim,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "seed": a.seed, "epochs": a.epochs, "samples": int(len(S)),
        "train": int(len(tr)), "val": int(len(va)), "groups": int(len(uniq)),
        "val_acc": round(acc, 4), "val_balacc": round(bal, 4),
        "majority_acc": round(maj, 4), "val_classes": used,
        "data_npz": os.path.relpath(a.npz, ROOT).replace("\\", "/"),
        "action_names": ACTION_NAMES, "seconds": round(time.time() - t0, 1),
        "source": "ui_train_model",
    }
    with open(a.out + ".meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("[ui_train] saved %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
