#!/usr/bin/env python
"""
remap_actions.py —— 把 20 维示范数据重映射到 22 维动作空间

背景（必须记住，否则数据全废）
------------------------------
动作空间从 20 维扩到 22 维时，索引**语义发生了移位**：

    20 维                  22 维
    0..8  走位             0..8   走位           （不变）
    9..13 单键             9..13  单键           （不变）
    14    extra            14     extra          （不变）
    --                     15     summon  新增
    --                     16     scroll  新增
    15    连招 c1a         17     连招 c1a
    16    连招 c1c3        18     连招 c1c3
    17    连招 c2a         19     连招 c2a
    18    连招 c2c3        20     连招 c2c3
    19    连招 c3a         21     连招 c3a

如果直接把旧 npz 塞进新模型训练，模型会把「连招」学成「放通灵」——
标签错误比没有数据更糟，因为它会被当成正确答案反复强化。

映射规则：15..19 → +2（因为 15、16 让位给了新增的两个道具位）

同时把 numeric 的第 15/16 维补 0：旧数据录制时这两个道具位根本不在
观测里，语义上等价于「当时没看到道具可用」，而旧数据也的确没用过它们。
"""
import argparse
import glob
import os

import numpy as np

OLD_COMBO_FIRST = 15
NEW_COMBO_FIRST = 17
NUM_ACTIONS_NEW = 22
NUMERIC_DIM = 32         # 观测向量维度，与动作数无关（别混）


def remap_actions(actions):
    a = np.asarray(actions, dtype=np.int64).copy()
    combo = a >= OLD_COMBO_FIRST
    a[combo] = a[combo] - OLD_COMBO_FIRST + NEW_COMBO_FIRST
    return a


def remap_numeric(num):
    """
    观测向量固定 32 维，**与动作数无关**（曾经把这里写成 22，导致训练时
    `addmm: mat1 and mat2 shapes cannot be multiplied (64x22 and 32x64)`）。

    旧数据的 [15][16] 本来就是 0（当时没有道具位观测），新语义下 0 等价于
    「道具不可用」，而旧数据确实没用过通灵/密卷 —— 语义一致，不用改。
    所以这里只做维度对齐，不填任何东西。
    """
    n = np.asarray(num, dtype=np.float32).copy()
    if n.shape[1] < NUMERIC_DIM:
        pad = np.zeros((n.shape[0], NUMERIC_DIM - n.shape[1]), np.float32)
        n = np.concatenate([n, pad], axis=1)
    elif n.shape[1] > NUMERIC_DIM:
        n = n[:, :NUMERIC_DIM]
    return n


def convert(src, dst):
    d = np.load(src, allow_pickle=True)
    frames = d["frames"]
    actions = d["actions"]
    numeric = d["numeric"]

    new_a = remap_actions(actions)
    new_n = remap_numeric(numeric)

    meta = {}
    if "meta" in d.files:
        try:
            meta["old_meta"] = str(d["meta"])
        except Exception:
            pass
    meta["remapped_from_20"] = True

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    np.savez_compressed(dst, frames=frames, actions=new_a, numeric=new_n,
                        meta=str(meta))
    return len(frames), new_a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data/demos", help="旧数据目录")
    ap.add_argument("--dst", default="data/demos_v3", help="输出目录")
    ap.add_argument("--keep-min-hp", type=float, default=0.05,
                    help="丢弃对手血量低于该值的帧（木桩已死，是废样本）")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.src, "*.npz")))
    if not files:
        print("没有找到 npz：%s" % args.src)
        return 1

    total = 0
    for f in files:
        name = os.path.basename(f)
        try:
            d = np.load(f, allow_pickle=True)
        except Exception as e:
            print("skip %s (%s)" % (name, e))
            continue
        n = d["numeric"]
        keep = n[:, 1] > args.keep_min_hp
        if keep.sum() == 0:
            print("skip %s (全部是对手已死的废样本)" % name)
            continue
        a = remap_actions(d["actions"][keep])
        nn = remap_numeric(n[keep])
        dst = os.path.join(args.dst, name)
        os.makedirs(args.dst, exist_ok=True)
        np.savez_compressed(dst, frames=d["frames"][keep], actions=a,
                            numeric=nn, meta="remapped_from_20")
        cnt = np.bincount(a, minlength=NUM_ACTIONS_NEW)
        used = [i for i in range(NUM_ACTIONS_NEW) if cnt[i] > 0]
        print("%-18s %5d/%5d 帧  动作种数=%2d" % (name, keep.sum(), len(n), len(used)))
        total += int(keep.sum())

    print("total frames: %d -> %s" % (total, args.dst))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
