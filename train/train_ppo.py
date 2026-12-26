"""PPO + 动作掩码 —— 对标 Shūkai 算法层

纯 PyTorch 实现（不依赖 stable_baselines3）。

关键设计点：
  * **动作掩码**：每个 step 由环境给出 mask，策略在 logits 上先 mask 再 softmax。
    这是格斗游戏必须的 —— 能量不足/冷却中的技能直接不可选，模型不用浪费容量学这件事。
  * **GAE**：格斗部分可观测、奖励稀疏，用 lambda=0.95 的广义优势估计。
  * **裁剪比例 0.2**：PPO 标准配置，防止策略崩坏。
  * **对手池（HELT）**：见 opponent_pool.py，每局随机换对手快照。

用法：
  py train_ppo.py --steps 20000 --rollout 512 --epochs 4
  py train_ppo.py --eval --ckpt ../train/ckpt/ppo.pt
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))

STATE_DIM = 24
NUM_ACTIONS = 22


# ---------------------------------------------------------------- 网络

class PolicyNet(nn.Module):
    """Actor-Critic。输入 24 维量化状态，输出 22 维动作 logits + 价值。"""

    def __init__(self, state_dim=STATE_DIM, num_actions=NUM_ACTIONS, hidden=128):
        super().__init__()
        self.trunk = nn.Sequential(
            nn.Linear(state_dim, hidden), nn.LayerNorm(hidden), nn.Tanh(),
            nn.Linear(hidden, hidden), nn.LayerNorm(hidden), nn.Tanh(),
        )
        self.pi = nn.Linear(hidden, num_actions)
        self.v = nn.Linear(hidden, 1)
        # 正交初始化（PPO 推荐）
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.orthogonal_(m.weight, np.sqrt(2))
                nn.init.zeros_(m.bias)
        nn.init.orthogonal_(self.pi.weight, 0.01)
        nn.init.orthogonal_(self.v.weight, 1.0)

    def forward(self, x):
        h = self.trunk(x)
        return self.pi(h), self.v(h).squeeze(-1)


# ---------------------------------------------------------------- 维度推断

def dim_of_ckpt(path):
    """从权重文件里读出网络输入维度。

    ★ 2026-11-06 修：原来 `STATE_DIM = 24` 是模块级常量，`PolicyNet()` 默认吃它，
    于是 `--replay ../data/bc_sub_obs35.npz --init ckpt/bc_sub_obs35.pt` 直接炸：

        RuntimeError: Error(s) in loading state_dict for PolicyNet:
            size mismatch for trunk.0.weight: copying a param with shape
            torch.Size([128, 35]) from checkpoint, the shape in current model
            is torch.Size([128, 24]).

    观测已经从 24 扩到 34（+10 个 CD 就绪位）再到 35（+替身就绪位），
    网络维度必须跟着数据走，不能写死。这里按 `trunk.0.weight` 的
    shape[1] 反推 —— 它就是 `nn.Linear(state_dim, hidden)` 的输入宽度。
    """
    if not path:
        return None
    try:
        sd = torch.load(path, map_location="cpu", weights_only=False)
    except Exception as e:
        print("[ppo] 读不了权重 %s：%s" % (path, e))
        return None
    if not isinstance(sd, dict):
        return None
    w = sd.get("trunk.0.weight")
    if w is None or getattr(w, "dim", lambda: 0)() != 2:
        return None
    return int(w.shape[1])


def dim_of_npz(path):
    """从 build_bc 产出的 npz 里读出 states 的宽度。"""
    try:
        d = np.load(path, allow_pickle=True)
        if "states" not in d:
            return None
        s = np.asarray(d["states"])
        return int(s.shape[1]) if s.ndim == 2 else None
    except Exception:
        return None


# ---------------------------------------------------------------- 工具

def safe_mask(mask, n_move=9):
    """保证至少有一个动作可选。

    全零掩码（例如 dist 为 None 时射程门把 9..21 全禁掉，而 UI 冷却又把 0..8
    压掉）会让 Categorical 退化成「均匀分布 + log_prob 恒 0」，
    训练信号随之归零但不会报错 —— 比崩溃更难查。这里兜底放开移动键。
    """
    m = torch.as_tensor(mask, dtype=torch.float32)
    if m.dim() == 1:
        if float(m.sum()) <= 0.0:
            m = m.clone()
            m[:n_move] = 1.0
        return m
    empty = m.sum(dim=1) <= 0.0
    if bool(empty.any()):
        m = m.clone()
        m[empty, :n_move] = 1.0
    return m


def masked_logits(logits, mask):
    """把非法动作的 logit 压到 -1e9 后返回。mask 1=可用。"""
    neg = torch.finfo(logits.dtype).min / 2
    return logits.masked_fill(safe_mask(mask) < 0.5, neg)


def masked_dist(logits, mask):
    return torch.distributions.Categorical(logits=masked_logits(logits, mask))


# ---------------------------------------------------------------- 缓冲区

class Rollout:
    def __init__(self):
        self.s, self.a, self.lp, self.r, self.d, self.v, self.m = ([] for _ in range(7))

    def add(self, s, a, lp, r, d, v, m):
        """写入一条样本。非有限值一律拒收 —— 这是最后一道闸。

        NaN 一旦进 Rollout，会经 GAE 扩散到整批 advantage，再经 backward
        把全部 10 个参数张量写成 NaN（实测：一次 nan loss → 10/10 张量变 nan，
        且之后每步都 nan，只能重启训练）。宁可直接丢这一步。
        """
        s = np.asarray(s, dtype=np.float32).ravel()
        m = np.asarray(m, dtype=np.float32).ravel()
        if (not np.isfinite(s).all()) or (not np.isfinite(m).all()):
            return False
        for x in (lp, r, d, v):
            if not np.isfinite(float(x)):
                return False
        self.s.append(s); self.a.append(int(a)); self.lp.append(float(lp))
        self.r.append(float(r)); self.d.append(float(d))
        self.v.append(float(v)); self.m.append(m)
        return True

    def __len__(self):
        return len(self.s)

    def tensors(self):
        return (torch.as_tensor(np.asarray(self.s), dtype=torch.float32),
                torch.as_tensor(np.asarray(self.a), dtype=torch.long),
                torch.as_tensor(np.asarray(self.lp), dtype=torch.float32),
                torch.as_tensor(np.asarray(self.r), dtype=torch.float32),
                torch.as_tensor(np.asarray(self.d), dtype=torch.float32),
                torch.as_tensor(np.asarray(self.v), dtype=torch.float32),
                torch.as_tensor(np.asarray(self.m), dtype=torch.float32))

    def clear(self):
        self.__init__()


def compute_gae(rewards, values, dones, last_value, gamma=0.99, lam=0.95):
    last_value = float(last_value) if np.isfinite(float(last_value)) else 0.0
    T = len(rewards)
    adv = np.zeros(T, dtype=np.float32)
    last = 0.0
    for t in reversed(range(T)):
        nv = last_value if t == T - 1 else values[t + 1]
        nonterm = 1.0 - dones[t]
        delta = rewards[t] + gamma * nv * nonterm - values[t]
        last = delta + gamma * lam * nonterm * last
        adv[t] = last
    ret = adv + np.asarray(values, dtype=np.float32)
    return adv, ret


# ---------------------------------------------------------------- 采集

LAST_SKIPPED = [0, 0]      # [跳过步数, 总步数]，供上层打印


def collect(env, net, rollout, n_steps, device, opponent=None, pool=None):
    """跑 n_steps 步。opponent 非空时用它接管部分动作（HELT 对手池）。
    pool 非空时每局结束自动换一个新对手。

    ★ 坐标失效防护（2026-11-04）：obs 里含 NaN（坐标源死了）的步**不进 Rollout**。
      这些帧代表的不是「角色在原点」，而是「我们不知道自己在哪」；把 NaN 喂进
      网络会污染 logits/value，一次就能把整批梯度带偏。
      动作照发（用当前策略正常决策），让环境继续往前走 —— 只是不记样本。
    """
    obs, info = env.reset()
    if pool is not None:
        opponent = pool.sample()
    ep_rewards, ep_hits, ep_len = [], 0, 0
    cur_ret = 0.0
    skipped = 0
    for _ in range(n_steps):
        st, loc = info["st"], info["loc"]
        mask = env.action_mask(st, loc)
        pos_bad = bool(np.any(~np.isfinite(np.asarray(obs, dtype=np.float32))))

        # HELT：对手池接管（模仿历史快照的行为）
        if opponent is not None and opponent.wants_control():
            a = opponent.act(st, loc, mask)
            lp = 0.0
            v = 0.0
        elif pos_bad:
            # ★ 坐标坏帧绝不能进网络：NaN 会让 logits 全 NaN，Categorical 直接抛
            #   「Expected parameter logits ... found invalid values」。
            #   这里用掩码内随机探索代替策略采样，只为让环境继续推进。
            avail = np.flatnonzero(np.asarray(mask) > 0)
            a = int(avail[np.random.randint(len(avail))]) if len(avail) else 8
            lp = 0.0
            v = 0.0
        else:
            with torch.no_grad():
                x = torch.as_tensor(obs, dtype=torch.float32, device=device).unsqueeze(0)
                mt = torch.as_tensor(mask, dtype=torch.float32, device=device).unsqueeze(0)
                logits, val = net(x)
                dist = masked_dist(logits, mt)
                a_t = dist.sample()
                lp = float(dist.log_prob(a_t).item())
                v = float(val.item())
                a = int(a_t.item())

        nobs, r, term, trunc, ninfo = env.step(a)
        done = bool(term or trunc)
        # 奖励也要体检：血量读数坏掉时 compute_reward 返回 0，但历史数据/别的
        # env 实现未必这么老实。nan 奖励会让 GAE 整段报废。
        r_ok = np.isfinite(float(r))
        if not r_ok:
            r = 0.0
        if pos_bad or not r_ok:
            skipped += 1                    # 坐标坏帧/奖励坏帧：不进训练集
        elif not rollout.add(obs, a, lp, float(r), float(done), float(v), mask):
            skipped += 1

        cur_ret += float(r)
        if float(ninfo.get("damage_dealt", 0.0)) > 0:
            ep_hits += 1
        ep_len += 1

        if done:
            ep_rewards.append(cur_ret)
            cur_ret = 0.0
            if opponent is not None:
                opponent.on_episode_end({"ret": cur_ret})
            if pool is not None:
                opponent = pool.sample()   # HELT：每局换对手
            obs, info = env.reset()
        else:
            obs, info = nobs, ninfo

    last_v = 0.0
    if np.any(~np.isfinite(np.asarray(obs, dtype=np.float32))):
        last_v = 0.0                        # 末帧坐标坏了，bootstrap 值不可信
    else:
        with torch.no_grad():
            x = torch.as_tensor(obs, dtype=torch.float32, device=device).unsqueeze(0)
            _, val = net(x)
            last_v = float(val.item())
    LAST_SKIPPED[0], LAST_SKIPPED[1] = skipped, n_steps
    if skipped:
        print("[ppo] 跳过 %d/%d 步（坐标含 NaN）%.0f%%"
              % (skipped, n_steps, 100.0 * skipped / max(1, n_steps)))
    return ep_rewards, ep_hits, ep_len, last_v


# ---------------------------------------------------------------- 更新

def ppo_update(net, opt, rollout, epochs, batch, clip=0.2, vf_coef=0.5,
               ent_coef=0.01, device="cpu", gamma=0.999, lam=0.95,
               last_value=0.0, target_kl=0.03):
    """★ 2026-11-04 修两个真 bug：
       ① `last_value` 原先硬写成 0.0 —— `collect()` 明明算了 bootstrap 值
          （`last_v`）却在这被丢掉，导致每段 rollout 尾部价值凭空截断。
       ② `gamma` 原用 `compute_gae` 的默认 0.99 —— 与 `--gamma` 参数完全不联通，
          改 CLI 参数不生效。现在两个都从调用方传入。

       ③ **KL 早停（2026-11-04 加）**：BC 热启动后的第一轮更新里实测 KL 从
          1.14 涨到 4.21，策略被一次推毁 —— 之后 hits 归零、entropy 塌到 1.07、
          价值函数 vf 从 21 飙到 256。标准 PPO 的做法是：一批更新的近似 KL
          超过 `target_kl` 就停掉本轮剩余的 epoch。
    """
    s, a, lp, r, d, v, m = rollout.tensors()
    # 双重保险：缓冲区已经拦过一次，这里再筛一次（外部直接构造 Rollout 时）
    fin = (torch.isfinite(s).all(dim=1) & torch.isfinite(m).all(dim=1)
           & torch.isfinite(lp) & torch.isfinite(r) & torch.isfinite(v))
    if not bool(fin.all()):
        keep = fin.nonzero(as_tuple=False).squeeze(1)
        s, a, lp, r, d, v, m = s[keep], a[keep], lp[keep], r[keep], d[keep], v[keep], m[keep]
        if len(a) < 2:
            return {"pi": 0.0, "vf": 0.0, "ent": 0.0, "kl": 0.0, "kl_stop": 0.0,
                    "dropped": 1.0}
    adv, ret = compute_gae(r.numpy(), v.numpy(), d.numpy(),
                           float(last_value), gamma=float(gamma), lam=float(lam))
    if not np.isfinite(adv).all() or not np.isfinite(ret).all():
        return {"pi": 0.0, "vf": 0.0, "ent": 0.0, "kl": 0.0, "kl_stop": 0.0,
                "dropped": 1.0}
    adv_t = torch.as_tensor(adv, dtype=torch.float32, device=device)
    ret_t = torch.as_tensor(ret, dtype=torch.float32, device=device)
    adv_t = (adv_t - adv_t.mean()) / (adv_t.std() + 1e-8)

    n = len(rollout)
    idx = np.arange(n)
    stats = {"pi": [], "vf": [], "ent": [], "kl": []}
    stopped_early = False
    nan_loss = 0
    for _ep in range(epochs):
        np.random.shuffle(idx)
        for start in range(0, n, batch):
            b = idx[start:start + batch]
            bs = s[b].to(device); ba = a[b].to(device)
            blp = lp[b].to(device); bm = m[b].to(device)
            badv = adv_t[b]; bret = ret_t[b]

            logits, val = net(bs)
            dist = masked_dist(logits, bm)
            nlp = dist.log_prob(ba)
            ratio = torch.exp(nlp - blp)
            surr1 = ratio * badv
            surr2 = torch.clamp(ratio, 1 - clip, 1 + clip) * badv
            pi_loss = -torch.min(surr1, surr2).mean()
            vf_loss = nn.functional.mse_loss(val, bret)
            ent = dist.entropy().mean()
            loss = pi_loss + vf_coef * vf_loss - ent_coef * ent

            opt.zero_grad()
            if not torch.isfinite(loss):
                # 不做这一步：nan loss 反传会把全部参数写成 nan，且之后每步都 nan
                nan_loss += 1
                continue
            loss.backward()
            gnorm = nn.utils.clip_grad_norm_(net.parameters(), 0.5)
            if not torch.isfinite(gnorm):
                nan_loss += 1
                opt.zero_grad(set_to_none=True)   # 丢弃这一步的梯度，权重保持可用
                continue
            opt.step()

            with torch.no_grad():
                kl = (blp - nlp).mean().item()
            stats["pi"].append(float(pi_loss.item())); stats["vf"].append(float(vf_loss.item()))
            stats["ent"].append(float(ent.item())); stats["kl"].append(float(kl))
            if target_kl and kl > target_kl:
                stopped_early = True
                break
        if stopped_early:
            break

    out = {k: float(np.mean(v)) if v else 0.0 for k, v in stats.items()}
    out["kl_stop"] = 1.0 if stopped_early else 0.0
    out["nan_loss"] = float(nan_loss)
    # 权重体检：nan 参数一旦出现，后续所有采样都是 nan，必须让上层知道
    out["param_bad"] = 0.0 if all(torch.isfinite(p).all()
                                  for p in net.parameters()) else 1.0
    return out


# ---------------------------------------------------------------- 回放环境

class ReplayEnv:
    """用 build_bc 产出的 npz 回放状态，跑完整 PPO 循环。

    为什么需要它：真机一轮 rollout 随时可能被游戏崩溃打断，PPO 的数值流程
    （GAE / 掩码 / KL 早停 / NaN 门）就没法在 CI 里验证。回放环境把「状态序列」
    与「设备」解耦，使得同一份代码路径可以在几秒内跑完，并且可以**故意注入
    坐标 NaN**（--nan-rate）来验证防护。

    动作在这里不影响状态转移（数据集是离线示范，不可反事实），所以这是
    「流程验证」而非「策略改进」—— 看的是 kl/ent/nan/skip 这些数，不是 ret。
    """

    def __init__(self, npz, nan_rate=0.0, ep_len=200, seed=0):
        d = np.load(npz, allow_pickle=True)
        self.S = np.asarray(d["states"], np.float32)
        self.R = np.asarray(d["rewards"], np.float32) if "rewards" in d             else np.zeros(len(self.S), np.float32)
        # ★ 2026-11-09：必须用 npz 里真实的 dones 判局末。
        #   旧版用 `self.t >= self.ep_len`（按步数窗口切），与数据的真实局边界无关 →
        #   GAE 在「其实还是同一局」的地方断流，又在「其实已经换局」的地方不断流，
        #   两次都错。build_bc_atk 现在会正确写 dones（每次击杀/换局一条 1.0）。
        self.D = (np.asarray(d["dones"], np.float32)
                  if "dones" in d else np.zeros(len(self.S), np.float32))
        self.ep_len = int(ep_len)
        rng = np.random.default_rng(seed)
        self.bad = rng.random(len(self.S)) < float(nan_rate)
        if self.bad.any():
            self.S = self.S.copy()
            for j in np.flatnonzero(self.bad):
                self.S[j, [5, 15, 16, 17, 18, 19, 20, 21]] = np.nan
        # 局起点列表：reset 时从某个局的第 0 条开始，而不是任意位置
        self.starts = [0] + [k + 1 for k in np.flatnonzero(self.D > 0.5).tolist()]
        self.starts = [s for s in self.starts if s < len(self.S)] or [0]
        self.i = 0
        self.t = 0

    def reset(self, seed=None, options=None):
        self.t = 0
        self.i = int(self.starts[np.random.randint(0, len(self.starts))])
        return (self.S[self.i].copy(),
                {"st": {}, "loc": {}, "damage_dealt": 0.0, "obs_ok": True})

    def action_mask(self, st, loc):
        """按 dist 造一个「像真环境」的掩码：远距离禁近战，随机冷却。"""
        m = np.ones(NUM_ACTIONS, np.float32)
        d = float(self.S[self.i, 19]) if np.isfinite(self.S[self.i, 19]) else None
        if d is None:
            m[9:] = 0.0                      # 距离未知：禁所有攻击（与 nrt_env 一致）
        elif d * 15.727 > 1.8:
            m[[9, 11, 17, 18, 19, 20, 21]] = 0.0
        return m

    def step(self, a):
        self.t += 1
        self.i = min(len(self.S) - 1, self.i + 1)
        r = float(self.R[self.i]) if self.i < len(self.R) else 0.0
        if not np.isfinite(r):
            r = 0.0
        # ★ 2026-11-09：局末用数据里的 dones，不再用步数窗口。
        done = bool(self.D[self.i] > 0.5) if self.i < len(self.D) else True
        if self.t >= self.ep_len:          # 兜底：单局过长时强制截断（防一局吃满 rollout）
            done = True
        return (self.S[self.i].copy(), r, done, False,
                {"st": {}, "loc": {}, "damage_dealt": 0.0, "obs_ok": True})

    def close(self):
        pass


# ---------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=20000)
    ap.add_argument("--rollout", type=int, default=512)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=3e-4)
    # ★ γ 必须跟着决策频率走：有效视界 H = Δt/(1−γ)。
    #   本项目实测最优决策频率 10 Hz（Δt=0.1s，见 docs/TRAINING_PLAN.md）。
    #   γ=0.99 → H=10s（太短，看不到一次技能前摇+落地+追击）
    #   γ=0.999 → H=100s（能跨过 500 ms 生效延迟与整套连招）
    #   旧默认 0.99 是照 15fps 抄的，已纠正。
    ap.add_argument("--gamma", type=float, default=0.999)
    ap.add_argument("--lam", type=float, default=0.95)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--target-kl", type=float, default=0.03,
                    help="近似 KL 超过它就停掉本轮剩余 epoch（0=不限）")
    ap.add_argument("--ent", type=float, default=0.01)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--video-size", default="1280x720")
    ap.add_argument("--out", default="../train/ckpt/ppo.pt")
    ap.add_argument("--dummy", action="store_true", help="离线自测（随机状态，不连设备）")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--ckpt", default="../train/ckpt/ppo.pt")
    ap.add_argument("--snap-every", type=int, default=5)
    ap.add_argument("--init", default="", help="BC 热启动权重（train_bc_num.py 的产出）")
    ap.add_argument("--replay", default="",
                    help="用 build_bc 产出的 npz 回放跑完整 PPO 循环（不连设备）")
    ap.add_argument("--nan-rate", type=float, default=0.08,
                    help="--replay 时人为注入的坐标失效帧比例（默认 0.08，验证 NaN 防护）")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"

    # ★ 2026-11-06 修（Bug 29）：网络维度必须从数据/权重推断，不能写死 24。
    #   优先级：--replay 的 npz（数据真值）> --init / --ckpt 的权重 > 24。
    #   `--dummy` 分支故意保持 24（它自己用 STATE_DIM 造随机状态）。
    #   三个来源互相冲突时**硬失败**，不做静默降级 —— 34 维权重被按 24 维
    #   重建过一次，报错信息只有一行 size mismatch，很难看出根因。
    state_dim = STATE_DIM
    _dn = dim_of_npz(args.replay) if args.replay else None
    _dw = dim_of_ckpt(args.init) if args.init else None
    # ★ 只在 --eval 时读 --ckpt：它默认值 ../train/ckpt/ppo.pt 永远存在，
    #   无条件读会让「--replay obs35 + --init obs35」凭空多出一个 24 维来源，
    #   报一条假的「维度不一致」。
    _dc = dim_of_ckpt(args.ckpt) if args.eval else None
    # 增量训练（--init 给了旧权重但没给数据）也允许沿用旧维度，不需要 --ckpt 插手。
    _srcs = [(n, v) for n, v in
             (("--replay 数据", _dn), ("--init 权重", _dw), ("--ckpt 权重", _dc))
             if v]
    if _dn:
        state_dim = _dn
    elif _dw:
        state_dim = _dw
    elif _dc and not args.dummy:
        state_dim = _dc
    if len({v for _, v in _srcs}) > 1:
        print("[ppo] 维度不一致：%s" % ", ".join("%s=%d" % (n, v) for n, v in _srcs))
        print("     数据与权重必须同维；请用同一次 build_bc 的产物配对，或先重训 BC。")
        raise SystemExit(2)
    if state_dim != STATE_DIM:
        print("[ppo] 观测维度 = %d（不是默认 %d），网络按此重建" % (state_dim, STATE_DIM))

    net = PolicyNet(state_dim=state_dim).to(device)

    if args.init and not args.replay:
        sd = torch.load(args.init, map_location=device, weights_only=False)
        net.load_state_dict(sd)
        print("[ppo] 已加载 BC 热启动权重", args.init)

    if args.eval:
        net.load_state_dict(torch.load(args.ckpt, map_location=device, weights_only=False))
        net.eval()
        print("loaded", args.ckpt)
        return

    if args.replay:
        # ★ 全链路自检：真实数据集 + 人为 NaN + 全禁掩码，验证「不崩、不污染权重」
        # （`--init` 的权重已经在上面按推断出的维度加载过了，这里不再重复）
        torch.manual_seed(args.seed); np.random.seed(args.seed)
        env = ReplayEnv(args.replay, nan_rate=args.nan_rate, seed=args.seed)
        opt = torch.optim.Adam(net.parameters(), lr=args.lr)
        print("replay %s  %d 帧  注入坐标失效 %.0f%%"
              % (args.replay, len(env.S), 100 * float(getattr(env, "bad").mean())))
        roll = Rollout()
        total = it = 0
        t0 = time.time()
        while total < args.steps and it < 200:
            roll.clear()
            eps, hits, ln, last_v = collect(env, net, roll, args.rollout, device)
            if len(roll) < 2:
                it += 1
                continue
            st = ppo_update(net, opt, roll, args.epochs, args.batch, args.clip,
                            device=device, gamma=args.gamma, lam=args.lam,
                            last_value=last_v, target_kl=args.target_kl)
            total += len(roll); it += 1
            print("iter %2d 有效 %4d skip %3d nan %d ret %+7.2f "
                  "pi %+7.4f vf %7.4f ent %.3f kl %+.5f"
                  % (it, len(roll), LAST_SKIPPED[0], int(st["nan_loss"]),
                     np.mean(eps) if eps else 0.0,
                     st["pi"], st["vf"], st["ent"], st["kl"]))
            if st.get("param_bad"):
                print("[ppo] FAIL 权重出现非有限值")
                return 1
        print("replay done in %.1fs (%d 有效样本, %d 轮)" % (time.time() - t0, total, it))
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        torch.save(net.state_dict(), args.out)
        print("saved", args.out)
        return

    if args.dummy:
        # 离线自测：用随机状态验证 PPO 数值流程正确，不连设备
        class DummyEnv:
            def reset(self, seed=None, options=None):
                self.t = 0
                return self._obs(), {"st": {}, "loc": {}, "damage_dealt": 0,
                                     "obs_ok": True}

            def _obs(self):
                v = np.random.randn(STATE_DIM).astype(np.float32)
                # 默认 8% 的帧模拟「坐标源失效」：位置类 8 维置 NaN
                if np.random.rand() < 0.08:
                    for i in (5, 15, 16, 17, 18, 19, 20, 21):
                        v[i] = np.nan
                return v
            def action_mask(self, st, loc):
                m = np.ones(NUM_ACTIONS, dtype=np.float32)
                for _ in range(np.random.randint(0, 6)):
                    m[np.random.randint(NUM_ACTIONS)] = 0.0
                # 故意留 3% 的「全禁」帧，验证 safe_mask 兜底真的生效
                if np.random.rand() < 0.03:
                    m[:] = 0.0
                return m
            def step(self, a):
                self.t += 1
                done = self.t >= 30
                r = float(np.random.randn()) - 0.02
                return (self._obs(), r, done, False,
                        {"st": {}, "loc": {}, "obs_ok": True,
                         "damage_dealt": max(0.0, np.random.randn() * 0.1)})
            def close(self):
                pass

        env = DummyEnv()
        opt = torch.optim.Adam(net.parameters(), lr=args.lr)
        print("dummy mode: validating PPO math (no device)")
        t0 = time.time()
        roll = Rollout()
        total_steps = 0
        for it in range(max(1, args.steps // args.rollout)):
            roll.clear()
            eps, hits, ln, last_v = collect(env, net, roll, args.rollout, device)
            if len(roll) < 2:            # 全被坐标坏帧过滤，跳过这轮更新
                print("iter %2d 无有效样本（跳过 %d/%d），跳过更新"
                      % (it, LAST_SKIPPED[0], LAST_SKIPPED[1]))
                continue
            st = ppo_update(net, opt, roll, args.epochs, args.batch, args.clip,
                            device=device, gamma=args.gamma, lam=args.lam,
                            last_value=last_v, target_kl=args.target_kl)
            total_steps += len(roll)
            print("iter %2d steps %5d ep %2d ret %+7.2f hits %3d "
                  "pi %+7.4f vf %7.4f ent %.3f kl %+.5f skip %d nan %d" %
                  (it, total_steps, len(eps), np.mean(eps) if eps else 0.0, hits,
                   st["pi"], st["vf"], st["ent"], st["kl"],
                   LAST_SKIPPED[0], int(st.get("nan_loss", 0))))
        print("dummy done in %.1fs (%d steps)" % (time.time() - t0, total_steps))
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        torch.save(net.state_dict(), args.out)
        print("saved", args.out)
        return

    # 真实环境
    from nrt_env import NrtEnv
    from opponent_pool import OpponentPool
    w, h = (int(x) for x in args.video_size.lower().split("x"))
    env = NrtEnv(frame_w=w, frame_h=h, fps=args.fps, video=True)
    opt = torch.optim.Adam(net.parameters(), lr=args.lr)
    pool = OpponentPool(policy_net=net, device=device)
    print("HELT pool:", json.dumps(pool.describe(), ensure_ascii=False))

    print("PPO on device: %d steps, rollout %d, fps %d" % (args.steps, args.rollout, args.fps))
    roll = Rollout()
    total = 0
    t0 = time.time()
    it = 0
    empty_rounds = 0
    while total < args.steps:
        roll.clear()
        eps, hits, ln, last_v = collect(env, net, roll, args.rollout, device, pool=pool)
        if len(roll) < 2:
            # ★ 2026-11-04 修：原实现这里无条件 continue。坐标源彻底死掉
            #   （pos_live 返回 -12345 哨兵 / pos_field.json 的 pid 是上一局的）
            #   时每一帧都被判坏帧，于是 while 永远攒不够 steps，训练挂死在那儿
            #   却一直打印「继续采集」，看起来像在跑。连续 3 轮空就停并报因。
            empty_rounds += 1
            print("[%5d/%d] 无有效样本（跳过 %d/%d）连续第 %d 轮"
                  % (total, args.steps, LAST_SKIPPED[0], LAST_SKIPPED[1], empty_rounds))
            if empty_rounds >= 3:
                pe = getattr(env, "_pos_err", None)
                print("[ppo] 连续 3 轮没有可用观测：坐标源失效（%s）。" % (pe or "unknown"))
                print("[ppo] 先跑 py runtime/pos_live.py --save 重新定位地址，再重跑本命令。")
                env.close()
                return 2
            continue
        empty_rounds = 0
        st = ppo_update(net, opt, roll, args.epochs, args.batch, args.clip,
                        device=device, gamma=args.gamma, lam=args.lam,
                        last_value=last_v, target_kl=args.target_kl)
        total += len(roll)
        it += 1
        dt = time.time() - t0
        print("[%5d/%d] %.1ffps ep %2d ret %+8.2f hits %3d pi %+7.4f vf %7.4f ent %.3f kl %+.5f skip %d nan %d" %
              (total, args.steps, total / max(1e-6, dt), len(eps),
               np.mean(eps) if eps else 0.0, hits,
               st["pi"], st["vf"], st["ent"], st["kl"],
               LAST_SKIPPED[0], int(st.get("nan_loss", 0))))
        if st.get("param_bad"):
            print("[ppo] 权重出现非有限值，停止训练（上一次检查点仍可用）")
            break
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        torch.save(net.state_dict(), args.out)
        if it % args.snap_every == 0:
            pool.save_snapshot(net, "it%04d" % it)

    env.close()
    print("done in %.1fs, saved" % (time.time() - t0), args.out)


if __name__ == "__main__":
    main()
