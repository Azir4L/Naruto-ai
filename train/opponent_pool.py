"""HELT 异构对手池 —— 对标 Shūkai 的训练范式层

Shūkai 的核心做法：不训一个大而全的策略，而是维护**一个异构对手池**，
让 agent 轮流对战不同强度/不同风格/不同角色的快照，从而在样本效率和泛化性
之间取得平衡（论文报告 22% 样本效率提升，仅训练 13% 角色即跨全部角色保持竞争力）。

火影这边的落地：
  对手池里放三类成员：
    1. **规则脚本**（rule_script）：固定连招序列，最弱但稳定，提供早期梯度。
    2. **历史快照**（snapshot）：训练过程中定期保存的策略，中强度，形成自博弈。
    3. **风格变体**（style）：同一快照加不同温度/偏置（激进/龟缩/技能流），
       制造多样性，避免 agent 只学会打一种对手。

每局（episode）开始按权重抽一个对手；对手只接管**一部分** step
（control_prob，例如 0.5 —— 一半时间它打，一半时间策略自己打），
这样既产生对抗信号，又不完全剥夺 agent 在真实对局里的决策样本。

用法：
  from opponent_pool import OpponentPool
  pool = OpponentPool(policy_net=net, device="cpu")
  opp = pool.sample()          # 每局开头调一次
  if opp.wants_control():      # 每个 step 问一次
      a = opp.act(st, loc, mask)
"""
import json
import os
import random

import numpy as np
import torch


# ---------------------------------------------------------------- 基类

class BaseOpponent:
    """对手统一接口。"""

    name = "base"

    def __init__(self, control_prob=0.5):
        self.control_prob = float(control_prob)

    def wants_control(self):
        return random.random() < self.control_prob

    def act(self, st, loc, mask):
        raise NotImplementedError

    def on_episode_end(self, stats=None):
        pass


# ---------------------------------------------------------------- 规则脚本

COMBO_SEQ = {
    # 名字: (起始距离要求, 动作序列)
    "rush": (0.35, [2, 9, 9, 10, 9]),          # 前冲 -> 普攻x2 -> 一技能 -> 普攻
    "combo1": (0.30, [17, 9, 10, 19]),          # c1a -> 普攻 -> 一技能 -> c3a
    "poke": (0.55, [10, 2, 9]),                 # 一技能摸奖 -> 前冲 -> 普攻
    "buff": (0.99, [16, 15, 8, 8]),             # 密卷 -> 通灵 -> 站桩
    "retreat": (0.20, [6, 6, 13, 8]),           # 后撤 -> 后撤 -> 替身 -> 站
}


class RuleScript(BaseOpponent):
    """固定连招序列，最弱但稳定。"""

    name = "rule"

    def __init__(self, seq=None, control_prob=0.5, cooldown=0.5):
        super().__init__(control_prob)
        self.seq_name = seq or random.choice(list(COMBO_SEQ.keys()))
        self._seq = COMBO_SEQ[self.seq_name][1]
        self._i = 0
        self._next_t = 0.0
        self.cooldown = cooldown

    def act(self, st, loc, mask):
        import time
        now = time.time()
        if now < self._next_t:
            return int(np.argmax(mask[:9]))  # 等待时走位
        a = self._seq[self._i % len(self._seq)]
        self._i += 1
        self._next_t = now + self.cooldown
        if 0 <= a < len(mask) and mask[a] > 0.5:
            return a
        allowed = np.nonzero(mask)[0]
        return int(allowed[0]) if len(allowed) else 8

    def on_episode_end(self, stats=None):
        self._i = 0


# ---------------------------------------------------------------- 历史快照

class Snapshot(BaseOpponent):
    """用一份历史策略快照当对手（自博弈）。"""

    name = "snap"

    def __init__(self, net, device="cpu", control_prob=0.5, temperature=1.0, tag=""):
        super().__init__(control_prob)
        self.net = net
        self.device = device
        self.temp = float(temperature)
        self.tag = tag

    def act(self, st, loc, mask):
        # 从 st/loc 反推 24 维向量（与 nrt_env.NrtEnv.observe 同构，简化版）
        v = _st_to_vec(st, loc)
        with torch.no_grad():
            x = torch.as_tensor(v, dtype=torch.float32, device=self.device).unsqueeze(0)
            mt = torch.as_tensor(mask, dtype=torch.float32, device=self.device).unsqueeze(0)
            logits, _ = self.net(x)
            neg = torch.finfo(logits.dtype).min / 2
            logits = logits.masked_fill(mt < 0.5, neg) / max(1e-6, self.temp)
            if self.temp <= 1e-3:
                return int(torch.argmax(logits, dim=-1).item())
            probs = torch.softmax(logits, dim=-1)
            return int(torch.multinomial(probs, 1).item())


def _st_to_vec(st, loc):
    """把 state dict + locate 结果转成 24 维向量（与 nrt_env 布局一致）。"""
    def f(x, d=0.0):
        try:
            return float(x)
        except Exception:
            return d

    hp_s = f(st.get("hp_self"))
    hp_o = f(st.get("hp_opp"))
    ch_s = f(st.get("chakra_self"))
    ch_o = f(st.get("chakra_opp"))
    items = st.get("item_cd") or {}
    cds = st.get("btn_cd") or {}
    dist = loc.get("dist")
    dist = 1.0 if dist is None else f(dist)
    facing = loc.get("facing")
    sp = loc.get("self_pos") or [0.5, 0.9]
    op = loc.get("opp_pos") or [0.5, 0.9]

    v = np.zeros(24, dtype=np.float32)
    v[0] = np.clip(hp_s, 0, 1)
    v[1] = np.clip(hp_o, 0, 1)
    v[2] = np.clip(hp_s - hp_o, -1, 1)
    v[3] = np.clip(ch_s, 0, 1)
    v[4] = np.clip(ch_o / 4.0, 0, 1)
    v[5] = 1.0
    v[6] = 1.0
    v[7] = 0.0
    v[8] = 1.0 - f(cds.get("attack"))
    v[9] = 1.0 - f(cds.get("skill1"))
    v[10] = 1.0 - f(cds.get("skill2"))
    v[11] = 1.0 - f(cds.get("skill3"))
    v[12] = 1.0 - f(cds.get("substitute"))
    v[13] = 1.0 - f(items.get("summon"))
    v[14] = 1.0 - f(items.get("scroll"))
    v[15] = np.clip(f(sp[0], 0.5), 0, 1)
    v[16] = np.clip(f(sp[1], 0.9), 0, 1)
    v[17] = np.clip(f(op[0], 0.5), 0, 1)
    v[18] = np.clip(f(op[1], 0.9), 0, 1)
    v[19] = np.clip(dist, 0, 1)
    v[20] = 1.0 if facing else 0.0
    return v


# ---------------------------------------------------------------- 池

class OpponentPool:
    """异构对手池：规则 + 快照 + 风格变体。"""

    def __init__(self, policy_net=None, device="cpu", snapshot_dir="../train/ckpt/pool",
                 max_snapshots=6, rule_weight=1.0, snap_weight=2.0):
        self.device = device
        self.snapshot_dir = os.path.abspath(snapshot_dir)
        os.makedirs(self.snapshot_dir, exist_ok=True)
        self.max_snapshots = max_snapshots
        self.members = []
        self.snaps = []
        self.rule_weight = rule_weight
        self.snap_weight = snap_weight

        # 1) 规则脚本（永远有几个，保证早期有信号）
        for seq in COMBO_SEQ:
            self.members.append((rule_weight, RuleScript(seq, control_prob=0.6)))

        # 2) 历史快照（从目录加载）
        self._load_snapshots(policy_net)

        # 3) 风格变体（用当前策略的不同温度）
        if policy_net is not None:
            for temp, tag in [(0.3, "sharp"), (1.0, "normal"), (2.0, "loose")]:
                sub = Snapshot(policy_net, device, control_prob=0.4, temperature=temp, tag=tag)
                self.members.append((snap_weight, sub))

    # -------------------------------------------------- 快照管理

    def _load_snapshots(self, policy_net=None):
        from train_ppo import PolicyNet
        files = sorted(f for f in os.listdir(self.snapshot_dir) if f.endswith(".pt"))
        # 只留最近 max_snapshots 个
        files = files[-self.max_snapshots:]
        self.snaps = []
        for f in files:
            p = os.path.join(self.snapshot_dir, f)
            try:
                net = PolicyNet().to(self.device)
                sd = torch.load(p, map_location=self.device, weights_only=False)
                if isinstance(sd, dict) and "state_dict" in sd:
                    sd = sd["state_dict"]
                net.load_state_dict(sd)
                net.eval()
                self.snaps.append((p, net))
                self.members.append((self.snap_weight, Snapshot(net, self.device, 0.5, 1.0, f)))
            except Exception as e:
                print("[pool] skip", f, e)

    def save_snapshot(self, policy_net, tag=None):
        """保存当前策略作为新快照，并裁掉最旧的。"""
        import time
        tag = tag or time.strftime("%H%M%S")
        p = os.path.join(self.snapshot_dir, "snap_%s.pt" % tag)
        torch.save(policy_net.state_dict(), p)
        files = sorted(f for f in os.listdir(self.snapshot_dir) if f.endswith(".pt"))
        for old in files[:-self.max_snapshots]:
            try:
                os.remove(os.path.join(self.snapshot_dir, old))
            except Exception:
                pass
        self._reload(policy_net)
        print("[pool] saved snapshot", p, "pool size", len(self.members))
        return p

    def _reload(self, policy_net=None):
        self.members = [(self.rule_weight, RuleScript(seq, control_prob=0.6))
                        for seq in COMBO_SEQ]
        self._load_snapshots(policy_net)
        if policy_net is not None:
            for temp, tag in [(0.3, "sharp"), (1.0, "normal"), (2.0, "loose")]:
                sub = Snapshot(policy_net, self.device, control_prob=0.4,
                               temperature=temp, tag=tag)
                self.members.append((self.snap_weight, sub))

    # -------------------------------------------------- 采样

    def sample(self, exclude_rule_only=False):
        if exclude_rule_only:
            pool = [m for m in self.members if isinstance(m[1], Snapshot)] or self.members
        else:
            pool = self.members
        ws = np.asarray([w for w, _ in pool], dtype=np.float32)
        ws = ws / ws.sum()
        i = int(np.random.choice(len(pool), p=ws))
        return pool[i][1]

    def __len__(self):
        return len(self.members)

    def describe(self):
        return {
            "total": len(self.members),
            "rules": sum(1 for _, m in self.members if isinstance(m, RuleScript)),
            "snapshots": sum(1 for _, m in self.members if isinstance(m, Snapshot)),
            "dir": self.snapshot_dir,
            "files": [os.path.basename(p) for p, _ in self.snaps],
        }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from train_ppo import PolicyNet

    net = PolicyNet()
    pool = OpponentPool(policy_net=net)
    print(json.dumps(pool.describe(), ensure_ascii=False, indent=1))
    # 自测：采样几个对手各跑一步
    st = {"hp_self": 0.9, "hp_opp": 0.5, "chakra_self": 0.6, "chakra_opp": 2,
          "item_cd": {"summon": 0, "scroll": 1},
          "btn_cd": {"attack": 0, "skill1": 0, "skill2": 0, "skill3": 1, "substitute": 0}}
    loc = {"dist": 0.25, "facing": 1, "self_pos": [0.3, 0.9], "opp_pos": [0.55, 0.85]}
    mask = np.ones(22, dtype=np.float32)
    mask[12] = 0.0  # skill3 冷却
    for i in range(6):
        o = pool.sample()
        acts = [o.act(st, loc, mask) for _ in range(5)]
        print("  %-18s ctrl=%s acts=%s" % (o.name + "/" + getattr(o, "tag", getattr(o, "seq_name", "")),
                                           o.wants_control(), acts))
    print("save snapshot ->", pool.save_snapshot(net, "test"))
    print(json.dumps(pool.describe(), ensure_ascii=False, indent=1))
