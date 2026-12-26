# -*- coding: utf-8 -*-
"""train_official.py —— 向官方 actionfight_ppo 结构靠拢的训练脚本

官方五档模型的输出是四个头：
  mask_action_fight[21] / mask_action_lr[3] / mask_action_ud[3] / v[1]
本脚本把当前 17 类平面动作拆成这三套动作标签，并同时训练 value 头：
  - 0..7 方向 → lr/ud 两维方向头；fight=none
  - 8 静止 → lr=none, ud=none；fight=none
  - 9..16 → 官方 fight 槽位映射（普攻/一技能/二技能/三技能/替身/派生/通灵/秘卷）
奖励用连续两拍的真实血差 shaped reward：(Δ对手血 - Δ我方血) * scale。
支持：BC（默认）+ 可选 --ppo-epochs 用同一数据做一轮离线裁剪策略改进。
"""
import argparse, json, os, sys
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 官方 fight 槽位: 0 none,1 attack,2 skill1,3 skill2,4 skill3,5 sub,6 summon,7 scroll
# 我们 9..16 → 官方槽位（14 子技能/派生先并入 16=c1a）
ACT2FIGHT = {9:1, 10:2, 11:3, 12:4, 13:5, 14:16, 15:6, 16:7}
# 方向: 0 N,1 NE,2 E,3 SE,4 S,5 SW,6 W,7 NW
ACT2LR = {0:1,1:2,2:2,3:2,4:1,5:0,6:0,7:0,8:1}
ACT2UD = {0:0,1:0,2:1,3:2,4:2,5:2,6:1,7:0,8:1}

class OfficialPolicy(nn.Module):
    def __init__(self, state_dim, hidden=256):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Linear(state_dim, hidden), nn.LayerNorm(hidden), nn.SiLU(),
            nn.Linear(hidden, hidden), nn.LayerNorm(hidden), nn.SiLU(),
        )
        self.fight = nn.Linear(hidden, 21)
        self.lr = nn.Linear(hidden, 3)
        self.ud = nn.Linear(hidden, 3)
        self.v = nn.Linear(hidden, 1)
    def forward(self, x):
        h = self.encoder(x)
        return self.fight(h), self.lr(h), self.ud(h), self.v(h).squeeze(-1)

def to_targets(actions):
    n = len(actions)
    fight = np.zeros(n, np.int64)
    lr = np.ones(n, np.int64)
    ud = np.ones(n, np.int64)
    for i, a in enumerate(actions.tolist()):
        if a in ACT2FIGHT: fight[i] = ACT2FIGHT[a]
        elif a in ACT2LR: lr[i] = ACT2LR[a]; ud[i] = ACT2UD[a]; fight[i] = 0
        else: lr[i] = 1; ud[i] = 1; fight[i] = 0
    return fight, lr, ud

def build_returns(S, groups, gamma=0.99, scale=10.0):
    """每拍 shaped reward + 组内折扣回报；组边界即 done。"""
    n = len(S)
    rew = np.zeros(n, np.float32)
    done = np.zeros(n, np.float32)
    for i in range(n):
        if i + 1 >= n or groups[i + 1] != groups[i]:
            done[i] = 1.0
            continue
        d_self = float(S[i+1, 0] - S[i, 0])   # 我方血量比例变化（负=受伤）
        d_opp = float(S[i, 1] - S[i+1, 1])    # 对手血量比例变化（正=我方造成伤害）
        rew[i] = float(np.clip((d_opp - d_self) * scale, -5.0, 5.0))
    ret = np.zeros(n, np.float32)
    run = 0.0
    for i in range(n-1, -1, -1):
        if done[i] > 0.5:
            run = rew[i]
        else:
            run = rew[i] + gamma * run
        ret[i] = run
    return rew, done, ret

def split_groups(groups, val_frac=0.15, seed=0):
    uniq = sorted(set(groups.tolist()))
    rng = np.random.default_rng(seed)
    rng.shuffle(uniq)
    nval = max(1, int(round(len(uniq) * val_frac)))
    val = set(uniq[:nval])
    tr = np.array([g not in val for g in groups.tolist()])
    va = ~tr
    return tr, va, sorted(val)

def metrics(model, X, yf, yl, yu, ret, device):
    model.eval()
    with torch.no_grad():
        x = torch.as_tensor(X, dtype=torch.float32, device=device)
        lf, ll, lu, v = model(x)
        pf = lf.argmax(1); pl = ll.argmax(1); pu = lu.argmax(1)
        acc_f = float((pf == torch.as_tensor(yf, device=device)).float().mean())
        acc_l = float((pl == torch.as_tensor(yl, device=device)).float().mean())
        acc_u = float((pu == torch.as_tensor(yu, device=device)).float().mean())
        mse = float(F.mse_loss(v, torch.as_tensor(ret, dtype=torch.float32, device=device)))
    return dict(fight=round(acc_f,4), lr=round(acc_l,4), ud=round(acc_u,4), v_mse=round(mse,4))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default="data/ui_live35.npz")
    ap.add_argument("--out", default="ckpt/official_policy.pt")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--val-frac", type=float, default=0.15)
    ap.add_argument("--ppo-epochs", type=int, default=0)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--gamma", type=float, default=0.99)
    a = ap.parse_args()
    torch.manual_seed(a.seed); np.random.seed(a.seed)
    d = np.load(a.npz, allow_pickle=True)
    S = np.asarray(d["states"], np.float32)
    A = np.asarray(d["actions"], np.int64)
    G = np.asarray(d["groups"])
    n, dim = S.shape
    yf, yl, yu = to_targets(A)
    rew, done, ret = build_returns(S, G, gamma=a.gamma)
    tr, va, val_groups = split_groups(G, a.val_frac, a.seed)
    print("[official] n=%d dim=%d train=%d val=%d groups=%d rew_mean=%.4f rew_nonzero=%.1f%%" % (
        n, dim, int(tr.sum()), int(va.sum()), len(set(G.tolist())), float(rew.mean()), 100*float((rew!=0).mean())))
    device = "cpu"
    model = OfficialPolicy(dim, a.hidden).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, a.epochs))
    Xtr = torch.as_tensor(S[tr]); Xva = torch.as_tensor(S[va])
    ftr = torch.as_tensor(yf[tr]); ltr = torch.as_tensor(yl[tr]); utr = torch.as_tensor(yu[tr]); rtr = torch.as_tensor(ret[tr])
    bs = 256
    best_score = -1.0
    best_state = None
    best_metrics = None
    for ep in range(a.epochs):
        model.train(); perm = torch.randperm(len(Xtr))
        tot = 0.0; nb = 0
        for k in range(0, len(Xtr), bs):
            idx = perm[k:k+bs]
            lf, ll, lu, v = model(Xtr[idx])
            loss = F.cross_entropy(lf, ftr[idx]) + F.cross_entropy(ll, ltr[idx]) + F.cross_entropy(lu, utr[idx]) + 0.2 * F.mse_loss(v, rtr[idx])
            opt.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step()
            tot += float(loss.detach()); nb += 1
        sched.step()
        if ep % 10 == 0 or ep == a.epochs-1:
            m = metrics(model, S[va], yf[va], yl[va], yu[va], ret[va], device)
            print("[official] ep %d loss %.3f val %s" % (ep+1, tot/max(1,nb), m))
        m_chk = metrics(model, S[va], yf[va], yl[va], yu[va], ret[va], device)
        score = (m_chk["fight"] + m_chk["lr"] + m_chk["ud"]) / 3.0
        if score > best_score:
            best_score = score; best_metrics = m_chk
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    if best_state is not None:
        model.load_state_dict(best_state)
        print("[official] best val ep saved score=%.4f %s" % (best_score, best_metrics))
    print("[official] BC final train", metrics(model, S[tr], yf[tr], yl[tr], yu[tr], ret[tr], device), "val", metrics(model, S[va], yf[va], yl[va], yu[va], ret[va], device))
    if a.ppo_epochs > 0:
        # 离线 PPO：以 BC 策略为旧策略做裁剪更新，防止幅度过大
        for g in opt.param_groups:
            g["lr"] = a.lr * 0.3
        model.eval()
        with torch.no_grad():
            old_lf, old_ll, old_lu, _ = model(Xtr)
            old_pf = F.log_softmax(old_lf, 1); old_pl = F.log_softmax(old_ll, 1); old_pu = F.log_softmax(old_lu, 1)
        old_logp = old_pf.gather(1, ftr[:,None]).squeeze(1) + old_pl.gather(1, ltr[:,None]).squeeze(1) + old_pu.gather(1, utr[:,None]).squeeze(1)
        # 优势 = 回报 - BC value
        with torch.no_grad():
            _, _, _, v0 = model(Xtr)
            adv = rtr - v0
            adv = (adv - adv.mean()) / (adv.std() + 1e-6)
        for ep in range(a.ppo_epochs):
            lf, ll, lu, v = model(Xtr)
            plf = F.log_softmax(lf,1).gather(1, ftr[:,None]).squeeze(1); pll = F.log_softmax(ll,1).gather(1, ltr[:,None]).squeeze(1); plu = F.log_softmax(lu,1).gather(1, utr[:,None]).squeeze(1)
            logp = plf + pll + plu
            ratio = torch.exp(logp - old_logp)
            pg = -torch.min(ratio * adv, torch.clamp(ratio, 1-a.clip, 1+a.clip) * adv).mean()
            loss = pg + 0.2 * F.mse_loss(v, rtr)
            opt.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step()
            print("[official] ppo ep %d pg %.4f" % (ep+1, float(pg.detach())))
        pm = metrics(model, S[va], yf[va], yl[va], yu[va], ret[va], device)
        print("[official] PPO final val", pm)
        pscore = (pm["fight"] + pm["lr"] + pm["ud"]) / 3.0
        if best_state is not None and pscore < best_score:
            model.load_state_dict(best_state)
            print("[official] PPO 未超过 BC 最佳 (%.4f < %.4f)，保留 BC 最佳权重" % (pscore, best_score))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    torch.save(model.state_dict(), a.out)
    meta = dict(kind="official_factorized", in_dim=dim, hidden=a.hidden, n_fight=21, n_lr=3, n_ud=3,
                act2fight=ACT2FIGHT, act2lr=ACT2LR, act2ud=ACT2UD, ppo_epochs=a.ppo_epochs,
                val_groups=val_groups, reward_scale=10.0, gamma=a.gamma)
    with open(a.out + ".meta.json", "w", encoding="utf-8") as f: json.dump(meta, f, ensure_ascii=False, indent=1)
    print("[official] saved", a.out)

if __name__ == "__main__":
    main()
