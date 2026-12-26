#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""坐标源全死时，collect 必须拒收全部样本（供 verify_obs_ppo 调用）。"""
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
sys.path.insert(0, os.path.join(HERE, "..", "train"))
import train_ppo as P


class DeadEnv:
    _pos_err = "坐标含 NaN/哨兵: self=(-12345.0, -12345.0, -12345.0)"

    def __init__(self):
        self.t = 0

    def _obs(self):
        v = np.ones(24, np.float32)
        v[[5, 15, 16, 17, 18, 19, 20, 21]] = np.nan
        return v

    def reset(self, seed=None, options=None):
        self.t = 0
        return self._obs(), {"st": {}, "loc": {}, "damage_dealt": 0.0}

    def action_mask(self, st, loc):
        m = np.zeros(22, np.float32)
        m[:9] = 1.0
        return m

    def step(self, a):
        self.t += 1
        return self._obs(), -0.25, False, self.t > 500, {"st": {}, "loc": {}, "damage_dealt": 0.0}

    def close(self):
        pass


def main():
    env, net, roll = DeadEnv(), P.PolicyNet(), P.Rollout()
    rounds = 0
    for _ in range(3):
        roll.clear()
        P.collect(env, net, roll, 64, "cpu")
        if len(roll) < 2:
            rounds += 1
    acc = len(roll)
    print("全坏帧回合 %d/3，最后一轮有效样本 %d" % (rounds, acc))
    print("PASS" if (rounds == 3 and acc == 0) else "FAIL")
    return 0 if (rounds == 3 and acc == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
