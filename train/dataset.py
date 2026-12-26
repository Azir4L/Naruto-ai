#!/usr/bin/env python
"""
dataset.py —— 采集数据 → 训练样本

数据来源两条：
  1. nrtcap 采集的 bin（只有画面，无动作标签）→ 用于自监督/世界模型
  2. recorder.py 录制的 demo（画面 + 动作 + 状态）→ 用于行为克隆

demo 格式（tools/recorder.py 写出，PC 侧 .npz）：
  frames   uint8  [N, 90, 160, 3]   RGB
  actions  int16  [N]               0..14 动作索引
  numeric  float32[N, 32]           数值特征（血量/能量/位置/距离…）
  meta     json                      录制信息

  from dataset import DemoDataset
  ds = DemoDataset('data/demos', label_map='bc')
"""
import json
import os
import glob

import numpy as np


NUM_ACTIONS = 22
FRAME_H, FRAME_W = 90, 160


class DemoDataset:
    """把所有 .npz demo 拼成一个训练集"""

    def __init__(self, root, label_map="bc", augment=False):
        self.root = root
        self.augment = augment
        self.files = sorted(glob.glob(os.path.join(root, "**", "*.npz"), recursive=True))
        if not self.files:
            raise FileNotFoundError(f"no .npz under {root}")

        frames, actions, numerics = [], [], []
        for f in self.files:
            d = np.load(f, allow_pickle=True)
            fr = d["frames"]
            ac = d["actions"].astype(np.int64)
            nu = d["numeric"] if "numeric" in d else np.zeros((len(ac), 32), np.float32)
            n = min(len(fr), len(ac), len(nu))
            frames.append(fr[:n])
            actions.append(ac[:n])
            numerics.append(nu[:n].astype(np.float32))

        self.frames = np.concatenate(frames)
        self.actions = np.concatenate(actions)
        self.numeric = np.concatenate(numerics)

        # 数值特征归一化（血量/能量天然 0..1，位置也是；距离 0..1）
        self.num_mean = self.numeric.mean(axis=0, keepdims=True)
        self.num_std = self.numeric.std(axis=0, keepdims=True) + 1e-6
        self.numeric_n = (self.numeric - self.num_mean) / self.num_std

    def __len__(self):
        return len(self.actions)

    def __getitem__(self, i):
        img = self.frames[i].astype(np.float32) / 255.0
        if self.augment and np.random.rand() < 0.5:
            # 只做左右轻微平移，不做水平翻转（会改变左右位置语义）
            dx = np.random.randint(-4, 5)
            img = np.roll(img, dx, axis=1)
        img = np.transpose(img, (2, 0, 1))           # CHW
        num = self.numeric_n[i]
        return img, num, self.actions[i]

    def stats(self):
        cnt = np.bincount(self.actions, minlength=NUM_ACTIONS)
        return {i: int(c) for i, c in enumerate(cnt) if c}


class FrameDataset:
    """只有画面（nrtcap bin），用于自编码器/世界模型"""

    def __init__(self, bins):
        import struct
        frames = []
        for b in bins:
            with open(b, "rb") as f:
                magic, w, h, c = struct.unpack("<IIII", f.read(16))
                assert magic == 0x4E525431, f"bad magic in {b}"
                rec = 8 + w * h * c
                while True:
                    buf = f.read(rec)
                    if len(buf) < rec:
                        break
                    arr = np.frombuffer(buf[8:], dtype=np.uint8).reshape(h, w, c)
                    frames.append(arr)
        self.frames = np.stack(frames) if frames else np.zeros((0, 90, 160, 3), np.uint8)

    def __len__(self):
        return len(self.frames)

    def __getitem__(self, i):
        img = self.frames[i].astype(np.float32) / 255.0
        return np.transpose(img, (2, 0, 1))
