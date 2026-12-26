#!/usr/bin/env python
"""
train_bc_num.py —— 纯数值行为克隆（24 维状态 → 22 维动作）

为什么需要这个
--------------
项目里原先有两套「行为克隆」：

    train/train_bc.py   读 data/demos/*.npz（含图像 frames + 32 维 numeric）
                        → model.NrtPolicy（视觉+数值双分支）
    train/build_bc.py   读 .cap/rollout*.jsonl（纯内存探测数据）
                        → data/bc.npz（24 维 states + actions）

两条链**从来没接上**：`build_bc.py` 辛辛苦苦产出的 bc.npz 没有任何脚本消费，
而 `train_bc.py` 要的图像 demo 是旧视觉路线的产物（现在状态全走内存，不再录屏）。
结果就是：能采数据、能造样本，但训不出能直接接 PPO 的策略。

本脚本补上这一段：读 build_bc 的产物，训一个与 `train_ppo.PolicyNet`
**结构完全一致**的数值策略（24 → 22），训完可直接作为 PPO 的热启动权重。

用法
----
    py build_bc.py --in ../.cap --out ../data/bc.npz      # 先造样本
    py train_bc_num.py --npz ../data/bc.npz --epochs 40   # 再训
    py train_bc_num.py --npz ../data/bc.npz --stats       # 只看数据

输出 `ckpt/bc_num.pt`，可被 `train_ppo.py --init ckpt/bc_num.pt` 加载。
"""
import argparse
import os
import time

import numpy as np
import torch
import torch.nn.functional as F

# 复用 PPO 的策略网络，保证权重可直接热启动
from train_ppo import PolicyNet, NUM_ACTIONS, STATE_DIM


def load_npz(path):
    d = np.load(path, allow_pickle=True)
    S = d["states"].astype(np.float32)
    A = d["actions"].astype(np.int64)
    usable = d["usable"] if "usable" in d else np.ones(len(A), dtype=bool)
    usable = np.asarray(usable, dtype=bool)
    groups = d["groups"] if "groups" in d else None
    return S, A, usable, groups


def split_by_group(groups, val_split, seed=0, key="group"):
    """按分组切分 train/val。

    ★ 为什么必须按分组切：BC 数据是 10 Hz 连续采样的，同一局相邻两帧的
      obs 差异极小、动作大概率相同。按帧随机切会把这些「近似复制品」同时
      分到 train 和 val 两侧，指标被系统性虚高。
    ★ key="group"（文件名#局号）留出的是「没见过的局」，但同一批采集的局
      共享对手、参数与采集器状态，仍有相关性；key="file" 留出整份日志 =
      「没见过的采集会话」，才是最硬的可泛化性检验。
    ★ groups 为空（老 npz）时退回按帧切分，并打印警告。
    """
    if groups is None:
        print("[bc_num] !! 数据没有 groups，按帧切分会虚高指标（建议重建 npz）")
        return None, None
    g = np.asarray(groups)
    if key == "time":
        # ★ 2026-11-08：按文件名里的 teach-YYYY-MMDD-HHMMSS- 时间戳切分。
        #   比 key="file" 更硬：file 只保证「没见过这份日志」，但同一天连续采的
        #   几份日志开局几乎相同（同对手、同复位、同召唤贴身），仍然互为近邻。
        #   实测同一批 1479 样本：随机分组 balacc 0.741，时间留出 0.500/0.403。
        def _ts(x):
            x = str(x)
            return (x.split("teach-")[-1] if "teach-" in x else x)[:11]
        t = np.array([_ts(x) for x in g])
        uniq_t = np.array(sorted(set(t.tolist())))
        n_val_t = max(1, int(round(len(uniq_t) * val_split)))
        val_t = set(uniq_t[-n_val_t:].tolist())        # 留出最晚的若干时间片
        va = np.array([i for i, x in enumerate(t) if x in val_t], dtype=np.int64)
        tr = np.array([i for i, x in enumerate(t) if x not in val_t], dtype=np.int64)
        print("[bc_num] 时间切分：%d 个时间片（%s … %s）→ val %d 片 / train %d 片（样本 %d / %d）"
              % (len(uniq_t), uniq_t[0] if len(uniq_t) else "",
                 uniq_t[-1] if len(uniq_t) else "",
                 len(val_t), len(uniq_t) - len(val_t), len(va), len(tr)))
        return tr, va
    if key == "file":
        g = np.array([str(x).split("#")[0] for x in g])
    uniq = np.array(sorted(set(g.tolist())))
    rng = np.random.RandomState(seed)
    rng.shuffle(uniq)
    n_val_g = max(1, int(round(len(uniq) * val_split)))
    val_g = set(uniq[:n_val_g].tolist())
    va = np.array([i for i, x in enumerate(g) if x in val_g], dtype=np.int64)
    tr = np.array([i for i, x in enumerate(g) if x not in val_g], dtype=np.int64)
    print("[bc_num] 分组切分(key=%s)：%d 组 → val %d 组 / train %d 组（样本 %d / %d）"
          % (key, len(uniq), len(val_g), len(uniq) - len(val_g), len(va), len(tr)))
    return tr, va


def class_weights(actions, n=NUM_ACTIONS):
    cnt = np.bincount(actions, minlength=n).astype(np.float64)
    cnt = np.maximum(cnt, 1.0)
    w = 1.0 / cnt
    w = w / w.sum() * n
    return torch.tensor(w, dtype=torch.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default="../data/bc.npz")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--out", default="ckpt/bc_num.pt")
    ap.add_argument("--val-split", type=float, default=0.15)
    ap.add_argument("--split-key", choices=["group", "file", "time"], default="group",
                    help="切分键：group=文件名#局号（留出没见过的局）；"
                         "file=只留文件名（留出没见过的采集会话）；"
                         "time=按采集时间前缀留出最晚的若干时间片（最接近真实泛化，"
                         "见 docs/BC_TEMPORAL_HOLDOUT.md）")
    ap.add_argument("--hidden", type=int, default=128)
    # ★ 2026-11-06：obs34 = 24 基础 + 10 CD 就绪位。默认按数据自动推断，
    #   显式传 --in-dim 可以强制对齐（比如拿 24 维验证集评 34 维权重时应该报错而不是静默）。
    ap.add_argument("--in-dim", type=int, default=0,
                    help="输入维度；0 = 按数据自动推断（24 或 34）")
    ap.add_argument("--stats", action="store_true", help="只打印数据分布，不训练")
    ap.add_argument("--allow-nan-drop", action="store_true", default=True,
                    help="丢掉坐标含 NaN 的样本（默认开；关掉会把『不知道在哪』当『在原点』）")
    # ★ 2026-11-07：这个脚本原来**完全没有种子**。实测同一份数据连跑三次，
    #   val_acc 落在 0.641 / 0.679 / 0.700，平衡 acc 0.837~0.861 —— 抖动比
    #   任何一次「改动收益」都大，导致 A/B 对照全是噪声。现在固定种子，
    #   并且把种子打进日志，任何比较都必须同种子。
    ap.add_argument("--seed", type=int, default=0, help="随机种子（固定后才能做 A/B 对照）")
    ap.add_argument("--cw", choices=["none", "inv", "sqrt"], default="none",
                    help="类权重模式。inv 是历史默认，但会把训练集 top1 压在 0.69（欠拟合）；"
                         "none 才能拟合到 0.999（见 docs/DIMENSION_LIMITS.md）")
    ap.add_argument("--best", choices=["ce", "acc"], default="acc",
                    help="选 best 模型的指标。ce 会因 val_ce 单调上升而停在前几拍")
    # ★ 2026-11-12：标签折叠。docs/BC_SCORE_FORENSICS.md 第十六章
    #   v14 配对 A/B：fold Δ +0.0330 ± 0.0089（4/4 seed 为正，2σ = 0.0177）显著；
    #   同一批数据上 obs50（8 个派生态）Δ −0.0095 无差别。
    #   折叠规则见 runtime/fold_map.py（与 .tmp/cv_pool.py 的 FOLD 表逐位一致）。
    #   注意：折叠后输出是 17 类，接管时必须用 fold_map.unfold() 还原，
    #   否则按 9 只会出普攻、把连段和长按全丢掉。
    ap.add_argument("--fold-actions", action="store_true",
                    help="建集时折叠标签（17..21/25/26→9，22..24→12），输出 17 类")
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    torch.backends.cudnn.deterministic = True

    if not os.path.exists(args.npz):
        raise SystemExit("找不到样本文件 %s —— 先跑 build_bc.py" % args.npz)
    print("[bc_num] seed=%d" % args.seed)

    S, A, usable, groups = load_npz(args.npz)
    n_all = len(A)
    n_usable = int(usable.sum())
    print("[bc_num] 样本 %d，坐标可用 %d (%.0f%%)" %
          (n_all, n_usable, 100.0 * n_usable / max(1, n_all)))
    in_dim = int(S.shape[1])
    if args.in_dim and args.in_dim != in_dim:
        raise SystemExit("[bc_num] --in-dim %d 与数据维度 %d 不符" % (args.in_dim, in_dim))
    print("[bc_num] 输入维度 %d%s" % (in_dim, "（含 CD 就绪位）" if in_dim > STATE_DIM else ""))

    if args.fold_actions:
        # 折叠规则与 runtime/fold_map.py / .tmp/cv_pool.py 的 FOLD 表逐位一致。
        # 放在「切分之前」，这样 groups 不变、留出集合不变，A/B 才是配对的。
        try:
            import sys as _sys
            _rt = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime")
            if _rt not in _sys.path:
                _sys.path.insert(0, _rt)
            import fold_map as _FM
            _before = len(set(A.tolist()))
            A = np.array([_FM.fold(a) for a in A], dtype=np.int64)
            _after = len(set(A.tolist()))
            print("[bc_num] --fold-actions：类别 %d → %d（17..21/25/26→9，22..24→12）"
                  % (_before, _after))
        except Exception as e:
            raise SystemExit("[bc_num] --fold-actions 失败：%s" % e)

    if args.allow_nan_drop:
        keep = usable
        S, A = S[keep], A[keep]
        print("[bc_num] 只保留坐标可用样本 → %d 条" % len(A))
    else:
        # 不丢的话至少把 NaN 置 0，避免网络前向直接炸
        S = np.nan_to_num(S, nan=0.0, posinf=0.0, neginf=0.0)
        print("[bc_num] 警告：保留 NaN 行（已置 0），这些行的位置语义是错的")

    if len(A) < 8:
        raise SystemExit("[bc_num] 有效样本太少（%d），先补采集" % len(A))

    if args.stats:
        cnt = np.bincount(A, minlength=NUM_ACTIONS)
        print("[bc_num] 动作分布:", {i: int(c) for i, c in enumerate(cnt) if c})
        print("[bc_num] 状态 min/max:", float(np.nanmin(S)), float(np.nanmax(S)))
        return

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)

    n = len(A)
    _tr, _va = split_by_group(groups, args.val_split, seed=args.seed, key=args.split_key)
    if _tr is None:
        n_val = max(1, int(n * args.val_split))
        idx = np.random.permutation(n)
        va_idx, tr_idx = idx[:n_val], idx[n_val:]
    else:
        tr_idx, va_idx = _tr, _va

    # ★ 2026-11-08 修：输出类别数必须按**数据里实际出现的最大动作索引**推。
    #   原代码用 `PolicyNet(state_dim=in_dim, hidden=...)`，而 PolicyNet 的
    #   num_actions 默认是模块级 NUM_ACTIONS=22 —— 但 2026-11-08 起动作空间
    #   已经是 27 维（22 基础 + 5 个长按派生 ult_a/ult_b/ult_c/c1La/c3La，
    #   见 runtime/nrt_actions.py 的 FIRST_HOLD/NUM_ACTIONS）。
    #   症状：`IndexError: Target 25 is out of bounds`，训练直接崩在第一个 batch。
    #   取 max(int(A_t.max()) + 1, NUM_ACTIONS) 而不是写死 27：老数据（只有 0..21）
    #   仍然训出 22 类，新的 27 类数据自动扩到 27，两种权重都能用。
    _amax = int(A.max())
    if args.fold_actions:
        # 折叠后只可能有 0..16，硬钉成 17 类输出：留一个 27 类头但只用 17 个
        # 会让 `--cw inv` 把 10 个零样本类的权重算成 inf，也让 ckpt 无谓变大。
        n_cls = 17
    else:
        n_cls = int(max(_amax + 1, NUM_ACTIONS))
    net = PolicyNet(state_dim=in_dim, num_actions=n_cls, hidden=args.hidden)
    if n_cls != NUM_ACTIONS:
        print("[bc_num] 输出类别 %d（数据里最大动作索引 %d；模块默认 %d）"
              % (n_cls, _amax, NUM_ACTIONS))
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, args.epochs))
    cw = None
    if args.cw == "inv":
        # ★ 2026-11-10 修：这里原先用模块默认 NUM_ACTIONS=22，而 v7/v8 数据的
        #   动作索引最大到 26（n_cls=27），torch 直接抛
        #   "weight tensor should be defined either for all 27 classes ... got [22]"。
        #   凡是 --cw inv/sqrt 的实验在此之前全部跑不起来。
        cw = class_weights(A[tr_idx], n=n_cls)
    elif args.cw == "sqrt":
        import collections as _c
        cnt = _c.Counter(A[tr_idx].tolist())
        w = np.asarray([1.0 / max(1e-6, float(cnt[int(c)]) ** 0.5) for c in range(n_cls)],
                       dtype=np.float32)
        seen = [c for c in range(n_cls) if cnt.get(c, 0) > 0]
        w[seen] = w[seen] / w[seen].mean()
        cw = torch.from_numpy(w)
    # cw=None：不加权（fit_probe 网格里训练集 top1 能到 0.999 的配方）
    print("[bc_num] train=%d val=%d params=%d  cw=%s  best=%s" %
          (len(tr_idx), len(va_idx), sum(p.numel() for p in net.parameters()),
           args.cw, args.best))

    S_t = torch.from_numpy(S)
    A_t = torch.from_numpy(A)
    best_ce, best_state = 1e9, None
    best_score = -1e9
    t0 = time.time()

    def eval_ce():
        net.eval()
        with torch.no_grad():
            logits, _ = net(S_t[va_idx])
            return float(F.cross_entropy(logits, A_t[va_idx]).item())

    def eval_score():
        """best=acc 时按平衡准确率选模型（val_ce 会单调上升，用它选会停在前几拍）。"""
        net.eval()
        with torch.no_grad():
            logits, _ = net(S_t[va_idx])
            pred = logits.argmax(1)
            y = A_t[va_idx]
            rec = []
            for c in y.unique().tolist():
                m = (y == c)
                if int(m.sum()) > 0:
                    rec.append(float((pred[m] == c).float().mean().item()))
            return float(np.mean(rec)) if rec else 0.0

    for ep in range(1, args.epochs + 1):
        net.train()
        perm = np.random.permutation(tr_idx)
        tl, tn = 0.0, 0
        for s in range(0, len(perm), args.batch):
            b = perm[s:s + args.batch]
            if len(b) < 2:
                continue
            logits, _ = net(S_t[b])
            loss = F.cross_entropy(logits, A_t[b], weight=cw)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
            opt.step()
            tl += float(loss) * len(b)
            tn += len(b)
        sched.step()
        if ep % max(1, args.epochs // 10) == 0 or ep == args.epochs:
            ce = eval_ce()
            sc = eval_score() if args.best == "acc" else -ce
            if (ce < best_ce) if args.best == "ce" else (sc > best_score):
                best_ce, best_score = ce, sc
                best_state = {k: v.clone() for k, v in net.state_dict().items()}
                hit = True
            else:
                hit = False
            print("ep%3d  train_loss=%.4f  val_ce=%.4f  val_balacc=%.4f%s"
                  % (ep, tl / max(1, tn), ce, eval_score(), "  ★best" if hit else ""))

    if best_state is not None:
        net.load_state_dict(best_state)
    acc = 0.0
    net.eval()
    with torch.no_grad():
        logits, _ = net(S_t[va_idx])
        acc = float((logits.argmax(1) == A_t[va_idx]).float().mean().item())
    torch.save(net.state_dict(), args.out)
    # ★ 元数据侧车：写 <out>.meta.json，防止「加载了维度不符的 ckpt 却不报错」
    #   的静默失效（check_ckpt 硬失败优于静默，见 runtime/ds_meta.py）。
    #   obs_ver 按 args 组合推断命名：fold 后 17 类记进 flags；in_dim 用实测
    #   states.shape[1]（本脚本 line 161 已算过）。
    try:
        import sys as _sys
        _rt = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "runtime")
        if _rt not in _sys.path:
            _sys.path.insert(0, _rt)
        import ds_meta as _DM
        _obs_ver = ("obs42+hist" if in_dim == 70 else
                    "obs42+hist+histmove" if in_dim == 79 else
                    "in_dim=%d" % in_dim)
        _DM.write_ckpt_meta(args.out, in_dim=int(in_dim), n_cls=int(n_cls),
                            obs_ver=_obs_ver,
                            flags={"fold_actions": bool(args.fold_actions)})
    except SystemExit:
        raise
    except Exception as _e:
        # 侧车写失败不吞训练成果：显式报错让操作者决定（硬失败优于静默）。
        raise SystemExit("[bc_num] 写 ckpt 元数据侧车失败：%s" % _e)
    if args.fold_actions:
        # 侧车文件：记录「这份权重输出的是折叠类，必须用 fold_map.unfold() 还原」。
        # 不写进 state_dict 是为了让 bc_actor.load_net 的 in_dim 推断逻辑一行不改。
        import json as _js
        _side = {
            "fold": True,
            "n_cls": int(n_cls),
            "folded_classes": list(range(17)),
            "note": "输出 17 类折叠标签（17..21/25/26→9，22..24→12），"
                    "接管时必须经 runtime/fold_map.unfold() 还原成 0..26",
            "npz": os.path.basename(args.npz),
            "in_dim": int(in_dim),
            "seed": int(args.seed),
        }
        with open(args.out + ".fold.json", "w", encoding="utf-8") as _f:
            _js.dump(_side, _f, ensure_ascii=False, indent=1)
        print("[bc_num] 折叠权重已标记 → %s.fold.json" % args.out)
    print("[bc_num] 完成 %.1fs  val_ce=%.4f  val_acc=%.3f  → %s"
          % (time.time() - t0, best_ce, acc, args.out))
    print("[bc_num] 可热启动 PPO: py train_ppo.py --init %s" % args.out)


if __name__ == "__main__":
    main()
