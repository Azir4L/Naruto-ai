#!/usr/bin/env python
"""
model.py —— 自动战斗策略网络

结构（够小、能进设备侧 onnxruntime）：
  视觉分支：4 层 stride-2 卷积 [3,90,160] → [128,6,10] → 全局池化 → 128
  数值分支：[32] → Linear(32,64) → ReLU → 64
  融合：concat(128+64=192) → Linear(192,192) → ReLU → Dropout
  输出：
    policy   [20]   动作 logits（0-7 摇杆 8向 / 8 静止 / 9-14 单键 / 15-19 划式连招）
    value    [1]    期望回报（给 RL 用）
    aux      [6]    辅助回归：hp_self/hp_opp/chakra 两路/dist（让视觉特征学到血量）

参数量约 300K，FP32 ONNX 约 1.2 MB，设备侧推理 < 5 ms。

  from model import NrtPolicy
  m = NrtPolicy()
"""
import torch
import torch.nn as nn
import torch.nn.functional as F


NUM_ACTIONS = 22
NUMERIC_DIM = 32
AUX_DIM = 6


class NrtPolicy(nn.Module):
    def __init__(self, num_actions=NUM_ACTIONS, numeric_dim=NUMERIC_DIM,
                 width=32, dropout=0.1):
        super().__init__()
        w = width
        # 视觉：90x160 → 45x80 → 23x40 → 12x20 → 6x10
        self.conv = nn.Sequential(
            nn.Conv2d(3, w, 5, stride=2, padding=2), nn.BatchNorm2d(w), nn.ReLU(inplace=True),
            nn.Conv2d(w, w * 2, 3, stride=2, padding=1), nn.BatchNorm2d(w * 2), nn.ReLU(inplace=True),
            nn.Conv2d(w * 2, w * 4, 3, stride=2, padding=1), nn.BatchNorm2d(w * 4), nn.ReLU(inplace=True),
            nn.Conv2d(w * 4, w * 4, 3, stride=2, padding=1), nn.BatchNorm2d(w * 4), nn.ReLU(inplace=True),
        )
        vis_dim = w * 4

        self.num_mlp = nn.Sequential(
            nn.Linear(numeric_dim, 64), nn.ReLU(inplace=True),
            nn.Linear(64, 64), nn.ReLU(inplace=True),
        )

        self.trunk = nn.Sequential(
            nn.Linear(vis_dim + 64, 192), nn.ReLU(inplace=True),
            nn.Dropout(dropout),
        )
        self.pi = nn.Linear(192, num_actions)
        self.v = nn.Linear(192, 1)
        self.aux = nn.Linear(192, AUX_DIM)

    def forward(self, img, num):
        f = self.conv(img)
        f = F.adaptive_avg_pool2d(f, 1).flatten(1)
        n = self.num_mlp(num)
        h = self.trunk(torch.cat([f, n], dim=1))
        return self.pi(h), self.v(h).squeeze(-1), self.aux(h)


class ValueCritic(nn.Module):
    """纯数值的价值网络（RL 阶段用，不依赖画面）"""

    def __init__(self, numeric_dim=NUMERIC_DIM, hidden=128):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(numeric_dim, hidden), nn.ReLU(inplace=True),
            nn.Linear(hidden, hidden), nn.ReLU(inplace=True),
            nn.Linear(hidden, 1),
        )

    def forward(self, num):
        return self.net(num).squeeze(-1)


def count_params(m):
    return sum(p.numel() for p in m.parameters())


if __name__ == "__main__":
    m = NrtPolicy()
    img = torch.zeros(2, 3, 90, 160)
    num = torch.zeros(2, 32)
    pi, v, aux = m(img, num)
    print("policy", tuple(pi.shape), "value", tuple(v.shape), "aux", tuple(aux.shape))
    print("params", count_params(m))
