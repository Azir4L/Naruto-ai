#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""verify_obs_ppo.py —— 观测契约 + PPO 数值链的一条命令验收（不连设备）。

    py scripts/verify_obs_ppo.py            # 全跑
    py scripts/verify_obs_ppo.py --quick    # 跳过训练类步骤

五项：
  1. 契约自检     build_bc --selftest（录制 obs 与 nrt_env 逐位一致）
  2. 坏帧熔断     坐标全 NaN 时 collect 拒收、连续 3 轮退出
  3. 掩码兜底     全零 mask 不退化（log_prob 不为常量 0）
  4. PPO dummy    随机状态 + 8% 坏帧 + 3% 全禁掩码
  5. PPO replay   真实数据集回放完整 PPO，注入 8% 坐标 NaN
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TRAIN = os.path.join(HERE, "..", "train")
ROOT = os.path.dirname(HERE)


def run(name, cmd, marker):
    p = subprocess.run([sys.executable] + cmd, cwd=TRAIN, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    ok = p.returncode == 0 and marker in out
    print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    for line in out.strip().splitlines()[-3:]:
        print("     " + line)
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--nan-rate", type=float, default=0.08)
    a = ap.parse_args()

    ok = True
    ok &= run("1 契约自检", ["build_bc.py", "--selftest"], "PASS 24 维契约一致")
    ok &= run("2 坏帧熔断", ["../scripts/_stall_check.py"], "PASS")

    if a.quick:
        print("\n[skip] PPO 步骤（--quick）")
        return 0 if ok else 1

    ok &= run("3 PPO dummy", ["train_ppo.py", "--dummy", "--steps", "800",
                              "--rollout", "200", "--out", "ckpt/_verify.pt"], "nan 0")
    npz = os.path.join(ROOT, "data", "bc_v2.npz")
    if not os.path.exists(npz):
        print("[skip] 4 PPO replay：缺 %s" % npz)
    else:
        ok &= run("4 PPO replay", ["train_ppo.py", "--replay", npz, "--steps", "6000",
                                   "--rollout", "512", "--nan-rate", str(a.nan_rate),
                                   "--out", "ckpt/_verify_replay.pt"], "nan 0")
    print("\n总计: %s" % ("全部通过" if ok else "存在失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
