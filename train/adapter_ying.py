# -*- coding: utf-8 -*-
"""在官方内置模型（pata_ai_*）的基础上继续训练。

## 为什么需要「适配层」而不是直接微调

官方模型的输入是 13 个张量，其中真正带语义的是：

    state_normalized [1,1008]   6 块 × 168 维（前 3 块我方、后 3 块对手）
    element_normals  [1,2280]   120 个元素 × 19 维（判定框表）
    skill_ids / hit_skill_ids / char_ids / item_ids / psy_ids ...
    scene_normalized [1,3]

我们的 24 维观测（`runtime/nrt_env.py` 的 `STATE_KEYS`）只覆盖其中极少数维度
（血量、奥义点、CD、位置、距离、朝向）。其余张量语义未知，且训练场里
`state_normalized` 等张量名字符串 0 命中（内置 AI 未实例化），拿不到真值输入。

所以这条路线的正确做法是：

    obs24 ──[可训练适配层]──> state_normalized[1008] + 其它张量置零
                                    │
                          [官方主干，冻结]  → l1/l2/l3
                                    │
                    ┌───────────────┼───────────────┬─────────┐
              fight[21]          lr[3]           ud[3]      v[1]
                    │               │               │
                    └────[动作投影]──┴───────────────┘
                                    │
                             我们的 22 维动作

**只训练适配层和（可选的）动作投影层，主干权重冻结**。这样：
- 官方学到的战斗常识（3.8M 参数）不丢；
- 我们用少量数据只需学「怎么把我的观测翻译成它看得懂的 1008 维」；
- 训练量从 3.8M 参数降到 ~1008×24 + 22×(256+256+256+256)，约 3 万参数。

## 用法

    # 自检（随机数据，验证前向与梯度链路）
    py adapter_ying.py --dummy

    # 用真实 BC 数据
    py build_bc.py --in ../.cap --out ../data/bc.npz
    py adapter_ying.py --npz ../data/bc.npz --epochs 60 --difficulty 影

    # 导出给 PPO 热启动（只导出适配层，主干每次现加载）
    py adapter_ying.py --npz ../data/bc.npz --save ckpt/adapter_影.pt
"""
import argparse
import os
import sys

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "train"))

import nrt_actions as A                                    # noqa: E402
import ying_torch as Y                                     # noqa: E402

NUM_ACTIONS = A.NUM_ACTIONS           # 22
STATE_DIM = 24                        # 我们的观测契约
STATE_NORM_DIM = 1008                 # 官方 state_normalized
BLOCK = 168                           # 官方每块维度，6 块
N_FIGHT, N_LR, N_UD = 21, 3, 3        # 官方三头

# 官方 action_mask_fight 的 21 个槽位 → 我们的动作下标。
# 我们的 9..16 = attack/skill1/skill2/skill3/sub/extra/summon/scroll，
# 17..21 = 五个连招。官方 fight 头里的顺序我们没有权威文档，
# 所以这里先用「恒等前 8 + 连招前 5」的保守投影，训练时由动作投影层自己学。
FIGHT_SLOT0 = 9


class Adapter(nn.Module):
    """obs24 → state_normalized[1008]，并产出三头的 mask。"""

    def __init__(self, dim=STATE_DIM, hidden=256, out=STATE_NORM_DIM):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(dim, hidden), nn.ReLU(),
            nn.Linear(hidden, hidden), nn.ReLU(),
            nn.Linear(hidden, out),
        )
        # 让输出从「接近 0」起步，避免一开始就把官方主干推到分布外
        nn.init.zeros_(self.net[-1].weight)
        nn.init.zeros_(self.net[-1].bias)

    def forward(self, obs):
        z = self.net(obs)
        # 官方 state 是 6 块 × 168；拆成 (B, 6, 168) 便于按块做归一化约束
        return z


class YingPolicy(nn.Module):
    """冻结的官方主干 + 可训练适配层 + 可训练动作投影层。"""

    def __init__(self, difficulty="影", freeze_trunk=True, ckpt_dir=None):
        super().__init__()
        self.difficulty = difficulty
        self.trunk = Y.load(difficulty)
        if freeze_trunk:
            for p in self.trunk.parameters():
                p.requires_grad_(False)
        self.freeze_trunk = freeze_trunk
        self.adapter = Adapter()

        # 主干末端特征维度：从 l3 的输出维推出来（256）
        l3 = dict(self.trunk.named_layers()).get("l3")
        feat = l3.out_features if l3 is not None else 256
        # 动作投影：把三头拼起来 → 我们的 22 维
        self.head = nn.Sequential(
            nn.Linear(N_FIGHT + N_LR + N_UD, feat), nn.ReLU(),
            nn.Linear(feat, NUM_ACTIONS),
        )
        self._feat = feat

    def trunk_layers(self):
        return dict(self.trunk.named_layers())

    def forward(self, obs, return_value=False):
        """obs: (B, 24) → logits (B, 22) [+ value (B,)]. """
        L = self.trunk_layers()
        st = self.adapter(obs)                       # (B, 1008)
        B = st.shape[0]

        # ---- 官方分支结构（从 tflite 实际层形状读出，非猜测） ----
        #   state_normalized[0:504]   → l_state_normalized_self   (504→256)
        #   state_normalized[504:]    → l_state_normalized_oppo   (504→256)
        #   skill_ids 等嵌入            → skill_embed_flatten_dense_* (384→256)  我们没有 → 零
        #   element_normals            → element_flatten_dense_*      (128→128)  我们没有 → 零
        #   concat(256,256,128)=640    → input_layer_concat_dense_*   (640→512)
        #   concat(scene[3], self512, opp512)=1027 → l1 (1027→512) → l2 (512→256)
        #   主干末端 h(256) → l3 (256→256) → 四头 (256→{21,3,3,1})
        z_skill = st.new_zeros((B, 384))
        z_elem = st.new_zeros((B, 128))
        sides = []
        for side, sl in (("self", slice(0, 504)), ("oppo", slice(504, 1008))):
            h_st = F.relu(L["l_state_normalized_%s" % side](st[:, sl]))        # 256
            h_sk = F.relu(L["skill_embed_flatten_dense_%s" % side](z_skill))   # 256
            h_el = F.relu(L["element_flatten_dense_%s" % side](z_elem))        # 128
            cat = torch.cat([h_st, h_sk, h_el], dim=1)                          # 640
            sides.append(F.relu(L["input_layer_concat_dense_%s" % side](cat)))  # 512
        scene = st.new_zeros((B, 3))
        h = torch.cat([scene, sides[0], sides[1]], dim=1)                       # 1027
        h = F.relu(L["l1"](h))                                                  # 512
        h = F.relu(L["l2"](h))                                                  # 256
        # 官方 l3 的输入是 l2 输出（256），l3 也是 256→256；末端四头接 l3
        h = F.relu(L["l3"](h))                                                  # 256

        logits_f = L["logits_p_action_fight"](h)
        logits_lr = L["logits_p_action_lr"](h)
        logits_ud = L["logits_p_action_ud"](h)
        v = L["logits_v"](h)

        cat = torch.cat([logits_f, logits_lr, logits_ud], dim=1)   # (B, 27)
        out = self.head(cat)
        if return_value:
            return out, v.squeeze(-1)
        return out

    def trainable_state_dict(self):
        sd = {"adapter": self.adapter.state_dict(), "head": self.head.state_dict()}
        return sd

    def load_trainable(self, path, map_location="cpu"):
        sd = torch.load(path, map_location=map_location, weights_only=False)
        self.adapter.load_state_dict(sd["adapter"])
        self.head.load_state_dict(sd["head"])
        return self

    def n_trainable(self):
        return sum(p.numel() for p in self.parameters() if p.requires_grad)


def load_npz(path):
    d = np.load(path, allow_pickle=True)
    S = d["states"].astype(np.float32)
    A_ = d["actions"].astype(np.int64)
    usable = d["usable"] if "usable" in d.files else np.ones(len(S), bool)
    return S, A_, np.asarray(usable, bool)


def _fill_nan(S):
    """位置类 NaN → 该列中位数（适配层需要有限输入）。"""
    out = S.copy()
    for c in range(out.shape[1]):
        col = out[:, c]
        bad = ~np.isfinite(col)
        if bad.any():
            good = col[~bad]
            out[bad, c] = float(np.median(good)) if good.size else 0.0
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default=os.path.join(ROOT, "data", "bc.npz"))
    ap.add_argument("--difficulty", default="影", choices=list(Y.MODELS))
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--val-ratio", type=float, default=0.15)
    ap.add_argument("--unfreeze-trunk", action="store_true",
                    help="同时微调主干（数据少时不要开）")
    ap.add_argument("--save", default="")
    ap.add_argument("--dummy", action="store_true", help="随机数据自检前向/梯度")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    a = ap.parse_args()

    if a.dummy:
        n = 512
        rng = np.random.default_rng(0)
        S = rng.random((n, STATE_DIM)).astype(np.float32)
        A_ = rng.integers(0, NUM_ACTIONS, n).astype(np.int64)
        usable = np.ones(n, bool)
        print("[dummy] 随机数据 %d 条（仅验证链路）" % n)
    else:
        if not os.path.exists(a.npz):
            print("找不到", a.npz, "→ 先跑 train/build_bc.py")
            return 2
        S, A_, usable = load_npz(a.npz)
        print("[load] %s  样本 %d  坐标可用 %d" % (a.npz, len(S), int(usable.sum())))

    if usable.sum() >= 32:
        S, A_ = S[usable], A_[usable]
    else:
        print("[warn] 可用样本只有 %d 条，改用全部样本（NaN 用中位数填）" % int(usable.sum()))
    S = _fill_nan(S)
    print("[data] 参与训练 %d 条，动作分布 %s" % (len(S), np.bincount(A_, minlength=NUM_ACTIONS).tolist()))

    dev = torch.device(a.device)
    # ★ 适配层输入维度必须跟数据走。2026-11-07 的 bug：写死 STATE_DIM=24，
    #   拿 34 维 npz 跑会崩在 `addmm: mat1 and mat2 shapes cannot be multiplied
    #   (64x34 and 24x256)`，而报错点在 F.linear 里，看不出是维度契约的问题。
    dim = int(S.shape[1])
    if dim != STATE_DIM:
        print("[model] 观测维度 = %d（不是默认 %d），适配层按此重建" % (dim, STATE_DIM))
    model = YingPolicy(a.difficulty, freeze_trunk=not a.unfreeze_trunk).to(dev)
    if dim != STATE_DIM:
        model.adapter = Adapter(dim=dim).to(dev)
    print("[model] 难度=%s  主干参数 %d（%s）  可训练参数 %d"
          % (a.difficulty,
             sum(p.numel() for p in model.trunk.parameters()),
             "已冻结" if not a.unfreeze_trunk else "会一起训练",
             model.n_trainable()))

    # 划分
    n = len(S)
    idx = np.random.default_rng(1).permutation(n)
    nval = max(1, int(n * a.val_ratio)) if n > 20 else 0
    va, tr = idx[:nval], idx[nval:]
    Xtr = torch.from_numpy(S[tr]).to(dev); Ytr = torch.from_numpy(A_[tr]).to(dev)
    if nval:
        Xva = torch.from_numpy(S[va]).to(dev); Yva = torch.from_numpy(A_[va]).to(dev)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, a.epochs))

    cw = None
    if len(tr):
        cnt = np.bincount(A_[tr], minlength=NUM_ACTIONS).astype(np.float32)
        cnt[cnt == 0] = 1.0
        cw = torch.from_numpy((cnt.sum() / (len(cnt) * cnt))).to(dev)
        cw = cw / cw.mean()

    best_va, best_sd = -1.0, None
    for ep in range(a.epochs):
        model.train()
        perm = torch.randperm(len(Xtr), device=dev)
        tot, cnt_ = 0.0, 0
        for i in range(0, len(perm), a.batch):
            b = perm[i:i + a.batch]
            logits = model(Xtr[b])
            loss = F.cross_entropy(logits, Ytr[b], weight=cw)
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            tot += float(loss) * len(b); cnt_ += len(b)
        sched.step()
        if nval and (ep % max(1, a.epochs // 10) == 0 or ep == a.epochs - 1):
            model.eval()
            with torch.no_grad():
                pred = model(Xva).argmax(1)
                acc = float((pred == Yva).float().mean())
            if acc > best_va:
                best_va = acc
                best_sd = {k: {n2: t.detach().clone() for n2, t in v.items()}
                           for k, v in model.trainable_state_dict().items()}
            print("  ep %3d  loss %.4f  val_acc %.3f" % (ep, tot / max(1, cnt_), acc))

    if best_sd is not None:
        model.adapter.load_state_dict(best_sd["adapter"])
        model.head.load_state_dict(best_sd["head"])
        print("[best] val_acc %.3f" % best_va)

    if a.save:
        p = a.save if os.path.isabs(a.save) else os.path.join(os.path.dirname(os.path.abspath(__file__)), a.save)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        torch.save({"adapter": model.adapter.state_dict(),
                    "head": model.head.state_dict(),
                    "difficulty": a.difficulty}, p)
        print("[save]", p)

    # ---- 前向自检：确认输出分布没有塌陷 ----
    model.eval()
    with torch.no_grad():
        probe = torch.zeros(3, dim, device=dev)
        probe[0, 0] = 1.0                       # 满血
        probe[1, 0] = 0.2; probe[1, 1] = 0.2     # 双方残血
        probe[2, 0] = 0.3                        # 我方残血
        lg, v = model(probe, return_value=True)
    print("[selfcheck] 三组探针 obs → 动作 argmax %s  value %s"
          % (lg.argmax(1).tolist(), [round(float(x), 3) for x in v]))
    print("[selfcheck] logits 有效（非常数）: %s" % (float(lg.std()) > 1e-6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
