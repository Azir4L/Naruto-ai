# -*- coding: utf-8 -*-
"""eval_bc —— 用「对的指标」评估 BC 是否学到了东西。

## 为什么需要这个脚本

`train_bc_num.py` 打印的 `val_acc` 一直低于多数类基线，看起来「BC 不如瞎猜」。
2026-11-05 追查发现这是**指标与损失不匹配**，不是模型没学到：

  · 损失用了 `class_weights()`，把 N 个类**拉成等权重**（实测每类总权重
    都是 27.7）。加权交叉熵的最优解因此偏向「均匀预测」，而不是「全押多数类」。
  · 但 `val_acc` 算的是**未加权**的 top-1 准确率。
  · 于是「一个好的加权模型」在 top-1 acc 上必然输给「一个差的全押多数类模型」。
    实测 bc_atk_q：模型 val_acc 0.265，多数类基线 0.325 —— 但模型是均匀的。

所以在类别不均衡的采集数据上，唯一诚实的指标是：
  · **平衡准确率（macro recall）** —— 每类命中率取平均，基线 = 1/K；
  · **macro F1**；
  · **逐类 recall** —— 看清它到底会哪几招、完全不会哪几招。

## 三家对照

同一个划分上比三个预测器，才算「学到了」：
  1. `model`  —— BC 网络
  2. `rule`   —— 距离桶 → 训练集最常见动作（无参数的强基线）
  3. `major`  —— 全押训练集多数类
任何一项若 model 都不比 rule 好，就不该拿它去热启动 PPO。

用法：
    py eval_bc.py --npz ../data/bc_atk_q.npz --ckpt ckpt/bc_atk_q.pt
    py eval_bc.py --npz ../data/bc_atk_q.npz --ckpt ckpt/bc_atk_q.pt --by-file
"""
import argparse
import collections
import json
import os

import numpy as np
import torch
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
DIST_IDX = 19          # obs24 里 dist 的下标（见 runtime/obs_contract.py）
MOVE = set(range(0, 9))


def load_net(ckpt, hidden, in_dim=0):
    """从 checkpoint 复原 PolicyNet（兼容只存 state_dict 的情况）。

    `in_dim=0` 时按 checkpoint 里 `in.weight` 的形状自动推断 —— obs34（34 维）
    和 obs24（24 维）的权重混用时**必须报错而不是静默重连**，否则评估结果全是假的。
    """
    import train_bc_num as T
    sd = torch.load(ckpt, map_location="cpu")
    if isinstance(sd, dict) and "state_dict" in sd:
        sd = sd["state_dict"]
    if not in_dim:
        # PolicyNet 的输入层是 `trunk.0.weight`（Sequential 里的第一层 Linear），
        # 不是 `in.weight` —— 老代码按错的键名找，永远找不到 → 静默退回 24 维,
        # 拿 34 维权重时直接 size mismatch。这里改成「找第一个 2 维权重」。
        for k, v in sd.items():
            if getattr(v, "dim", lambda: 0)() == 2 and k.endswith("weight"):
                in_dim = int(v.shape[1])
                break
    # ★ 2026-11-08：hidden 与 num_actions 也要按 checkpoint 推断。
    #   症状：评估 hidden=256 / 27 类的 ckpt 报
    #     size mismatch for trunk.0.weight: [256,42] vs [128,42]
    #     size mismatch for pi.weight:      [27,256]  vs [22,128]
    #   根因：`in_dim` 已有推断，但 `hidden` 用的是 CLI 默认 128、
    #   `num_actions` 用的是 `train_ppo.NUM_ACTIONS=22`（动作空间早就是 27）。
    #   这里从权重形状反推，CLI 显式传值仍优先。
    if not hidden or int(hidden) == 128:
        for k, v in sd.items():
            if k == "trunk.0.weight" and getattr(v, "dim", lambda: 0)() == 2:
                hidden = int(v.shape[0])
                break
    _n_out = 0
    for k, v in sd.items():
        if k == "pi.weight" and getattr(v, "dim", lambda: 0)() == 2:
            _n_out = int(v.shape[0])
            break
    net = T.PolicyNet(state_dim=(in_dim or T.STATE_DIM), hidden=hidden,
                      num_actions=(_n_out or T.NUM_ACTIONS))
    net.load_state_dict(sd)
    net.eval()
    return net


def preds_model(net, S):
    with torch.no_grad():
        logits, _ = net(torch.from_numpy(S))
    return logits.argmax(1).numpy()


def preds_rule(S, A, tr, te, buckets):
    """距离桶 → 训练集在该桶最常见的动作；桶内没样本则退多数类。"""
    d = S[:, DIST_IDX]
    glob = collections.Counter(A[tr].tolist()).most_common(1)[0][0]
    table = {}
    for k, (lo, hi) in enumerate(buckets):
        sel = [a for a, i in zip(A[tr], tr) if lo <= d[i] < hi]
        if sel:
            table[k] = collections.Counter(sel).most_common(1)[0][0]
    out = []
    for i in te:
        p = glob
        for k, (lo, hi) in enumerate(buckets):
            if lo <= d[i] < hi:
                p = table.get(k, glob)
                break
        out.append(p)
    return np.asarray(out)


def preds_major(A, tr, te):
    m = collections.Counter(A[tr].tolist()).most_common(1)[0][0]
    return np.full(len(te), m)


def metrics(name, y_true, y_pred, classes):
    """top-1 / macro recall / macro F1，并给出 1/K 与多数类两个基线。"""
    n = len(y_true)
    hit = float((y_true == y_pred).mean()) if n else 0.0
    recalls, f1s = [], []
    per = {}
    for c in classes:
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        r = tp / (tp + fn) if (tp + fn) else 0.0
        p = tp / (tp + fp) if (tp + fp) else 0.0
        f = 2 * p * r / (p + r) if (p + r) else 0.0
        recalls.append(r)
        f1s.append(f)
        per[c] = (r, p, tp + fn)
    maj = collections.Counter(y_true.tolist()).most_common(1)[0][1] / n if n else 0.0
    return {
        "name": name, "n": n,
        "top1": hit, "top1_major": maj,
        "macro_recall": float(np.mean(recalls)) if recalls else 0.0,
        "macro_recall_base": 1.0 / max(1, len(classes)),
        "macro_f1": float(np.mean(f1s)) if f1s else 0.0,
        "per_class": per,
    }


def show(m):
    print("  %-7s n=%3d  top1=%.3f(基线%.3f)  平衡acc=%.3f(基线%.3f)  macroF1=%.3f"
          % (m["name"], m["n"], m["top1"], m["top1_major"],
             m["macro_recall"], m["macro_recall_base"], m["macro_f1"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--ckpt", default="")
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--in-dim", type=int, default=0,
                    help="输入维度；0 = 从 ckpt 的 in.weight 自动推断")
    ap.add_argument("--val-split", type=float, default=0.15)
    ap.add_argument("--bins", type=int, default=8)
    ap.add_argument("--by-file", action="store_true",
                    help="按分组（文件名#局号）切分；数据里有 groups 时这是默认行为")
    ap.add_argument("--by-frame", action="store_true",
                    help="强制按帧随机切分（会导致相邻帧泄漏，仅用于和历史数字对照）")
    ap.add_argument("--holdout", type=float, default=0.34,
                    help="按分组切分时留出的组比例")
    ap.add_argument("--split-key", choices=["group", "file", "time"], default="group",
                    help="group=文件名#局号；file=只留文件名（最严格）；"
                         "time=按采集时间前缀留出（断开时间相邻，最接近真实泛化）")
    ap.add_argument("--time-cut", default="",
                    help="--split-key time 的分界前缀（如 14 表示 teach-1108-14* 之后全部留出）；"
                         "留空则自动取中位数")
    # ★ 2026-11-10（BC_SCORE_FORENSICS 的未做待办）：
    #   eval_bc 以前用 `rng.choice(uniq, holdout)` 随机抽组，train_bc_num 用
    #   `sorted(uniq)[:n_val]` 取字典序前 n 组 —— 同一个 npz、同一份 ckpt，
    #   两个脚本评的是**两个不同的 val 集**，所以出现过 0.811 / 0.482 这种
    #   「同一模型两种分数」。加这个开关后两边共用同一套索引。
    ap.add_argument("--train-split", action="store_true",
                    help="复用 train_bc_num.split_by_group 的切分（seed/val-split/split-key 全部对齐），"
                         "得到的就是训练时真正用来选 best 的那个 val 集")
    ap.add_argument("--seed", type=int, default=0, help="与 train_bc_num --seed 一致（--train-split 时生效）")
    ap.add_argument("--recall-scope", choices=["val", "all"], default="val",
                    help="平衡准确率在哪些类上平均：val=只在验证集出现过的类（与 "
                         "train_bc_num.eval_score 完全一致）；all=全数据集类别（缺失类记 0，"
                         "会把分数压低，只用于和历史数字对照）")
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S, A = z["states"].astype(np.float32), z["actions"].astype(np.int64)
    files = z["files"] if "files" in z.files else None
    if files is None and "groups" in z.files:
        # build_bc_atk.py 写的是 groups（文件名#局号）；按它切分比按帧切分严格得多
        files = z["groups"]
    classes = sorted(set(A.tolist()))
    print("[eval] 样本 %d  类别 %s" % (len(A), classes))

    if a.by_frame:
        idx = np.random.RandomState(0).permutation(len(A))
        nv = max(1, int(len(A) * a.val_split))
        va, tr = np.sort(idx[:nv]), np.sort(idx[nv:])
        print("[eval] !! 按帧切分：val 里约一半样本能在 train 找到近邻，指标虚高（仅作对照）")
    elif files is not None and a.split_key == "time":
        # ★ 2026-11-08：按文件名里的 teach-YYYY-MMDD-HHMMSS- 时间戳切分。
        #   理由见 docs/BC_TEMPORAL_HOLDOUT.md：同一批连续采集的局开局几乎相同，
        #   随机分组切分会被「同期近邻」抬高 0.24~0.34 平衡 acc。
        def _ts(x):
            x = str(x)
            try:
                if "teach-" in x:
                    x = x.split("teach-")[-1]
                return x[:11]          # 形如 1108-143850
            except Exception:
                return ""
        _t = np.array([_ts(x) for x in files])
        uniq_t = sorted(set(_t.tolist()))
        cut = a.time_cut
        if not cut:
            cut = uniq_t[len(uniq_t) // 2] if uniq_t else ""
        va = np.array([i for i, v in enumerate(_t.tolist()) if v >= cut], dtype=int)
        tr = np.array([i for i, v in enumerate(_t.tolist()) if v < cut], dtype=int)
        print("[eval] 按时间切分：cut=%s  时间前缀 %d 个（%s … %s）"
              % (cut, len(uniq_t), uniq_t[0] if uniq_t else "", uniq_t[-1] if uniq_t else ""))
    elif files is not None:
        _g = np.asarray(files)
        if a.train_split:
            # ★ 与训练完全同一切分（这是本轮要修的那个口径分歧）
            import sys as _sys
            _sys.path.insert(0, HERE)
            from train_bc_num import split_by_group as _sbg
            tr, va = _sbg(_g, a.val_split, seed=a.seed, key=a.split_key)
            tr = np.asarray(tr, dtype=int)
            va = np.asarray(va, dtype=int)
        else:
            if a.split_key == "file":
                _g = np.array([str(x).split("#")[0] for x in _g])
            uniq = sorted(set(_g.tolist()))
            rng = np.random.RandomState(0)
            held = set(rng.choice(uniq, size=max(1, int(len(uniq) * a.holdout)), replace=False).tolist())
            va = np.array([i for i, f in enumerate(_g) if f in held], dtype=int)
            tr = np.array([i for i, f in enumerate(_g) if f not in held], dtype=int)
            print("[eval] 按分组划分(key=%s)：留出 %d / %d 组（随机抽组，与 train_bc_num 不一致）"
                  % (a.split_key, len(held), len(uniq)))
    else:
        idx = np.random.RandomState(0).permutation(len(A))
        nv = max(1, int(len(A) * a.val_split))
        va, tr = np.sort(idx[:nv]), np.sort(idx[nv:])
        print("[eval] !! 数据没有 groups，只能按帧切分，指标偏高")
    print("[eval] train=%d val=%d" % (len(tr), len(va)))
    if len(va) == 0:
        return 2

    xs = np.linspace(0.0, 9.0, a.bins + 1)
    buckets = [(xs[i], xs[i + 1]) for i in range(a.bins)]

    # ★ 2026-11-10：平衡准确率的「类集合」必须和 train_bc_num.eval_score 一致。
    #   train 那边是 `for c in y.unique()` —— 只在 val 出现过的类上求 recall 平均；
    #   eval 这边原来遍历全部 classes，val 里没有的类 recall 记 0 一起平均，
    #   于是同一个 ckpt 会系统性低几个点。这就是 0.2588 vs 0.304 的另一半来源。
    _cls = list(classes)
    if a.recall_scope == "val":
        _cls = sorted(set(A[va].tolist()))
        print("[eval] 平衡准确率只在 val 出现的 %d 类上平均（与 train_bc_num.eval_score 同定义）"
              % len(_cls))
    else:
        print("[eval] 平衡准确率在全部 %d 类上平均（val 缺失类记 0）" % len(_cls))

    results = []
    results.append(metrics("major", A[va], preds_major(A, tr, va), _cls))
    results.append(metrics("rule", A[va], preds_rule(S, A, tr, va, buckets), _cls))
    if a.ckpt and os.path.exists(a.ckpt):
        net = load_net(a.ckpt, a.hidden, a.in_dim)
        got = int(next(iter(net.parameters())).shape[1])
        if got != S.shape[1]:
            raise SystemExit("[eval] ckpt 输入维度 %d ≠ 数据维度 %d（obs24 vs obs34 混用了？）"
                             % (got, S.shape[1]))
        results.append(metrics("model", A[va], preds_model(net, S[va]), _cls))
    else:
        print("[eval] 没给 --ckpt，跳过模型")

    print("\n=== 三家对照（同一验证集）===")
    for m in results:
        show(m)

    print("\n=== 逐类 recall（model / rule）===")
    mm = {m["name"]: m for m in results}
    # ★ 2026-11-10：per_class 的键集合现在跟着 --recall-scope 走（默认只有 val 出现的类），
    #   直接用 classes 索引会 KeyError。这里取并集并跳过「本 val 集里 0 个样本」的类。
    for c in sorted(set(_cls) | set(classes)):
        mn = mm["model"]["per_class"].get(c) if "model" in mm else None
        rr = mm["rule"]["per_class"].get(c)
        if mn is None and rr is None:
            continue
        if (mn[2] if mn else 0) == 0 and (rr[2] if rr else 0) == 0:
            continue
        mn = mn or (0.0, 0.0, 0)
        rr = rr or (0.0, 0.0, 0)
        print("  %2d   model %.3f (%d 个)   rule %.3f (%d 个)"
              % (c, mn[0], mn[2], rr[0], rr[2]))

    if "model" in mm:
        print("\n=== 判据 ===")
        ok = (mm["model"]["macro_recall"] > mm["rule"]["macro_recall"] + 0.05
              and mm["model"]["macro_recall"] > mm["model"]["macro_recall_base"] + 0.05)
        print("  model 平衡acc %.3f  vs  rule %.3f  vs  1/K %.3f  → %s"
              % (mm["model"]["macro_recall"], mm["rule"]["macro_recall"],
                 mm["model"]["macro_recall_base"],
                 "BC 确实学到东西，可用于热启动" if ok else
                 "BC 没超过规则基线，不该拿去热启动 PPO"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
