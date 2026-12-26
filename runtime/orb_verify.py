#!/usr/bin/env python
"""
orb_verify.py —— 对候选地址做多轮因果验证，锁定奥义点字段

orb_diag 在 fighter 段里找到 20 个「4→3→4 会变回去」的槽，需要继续区分：
  * 真的点数/已用点数（跟着视觉亮点数走）
  * 一次性的「刚用过替身」标志（只在替身瞬间置位）

判据（强因果）
--------------
让视觉亮点数经历 `4 → 3 → 4 → 3 → 4`（替身、命中、替身、命中），
候选的第 4 个 int32 必须依次等于 `f(4), f(3), f(4), f(3), f(4)`，
即 **同一映射 f 从视觉点数推出来**。

用法
----
    py orb_verify.py --addrs 0x7da6bb48e778,0x7da6bb4c3948
    py orb_verify.py --from-diag        # 自动复跑 diag 取候选后再验证
"""
import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import nrtnet
import panel as P
import relaunch as R
from orb_full3 import (dots, nlit, hp_self, reset_and_heal,
                       hit_to_4, sub_to_3, read_bits)

DOT_ON = 0.15


def read1(rd, addr):
    try:
        v = rd.read_u32([addr])[0]
        return int(v) & 0xFFFFFFFF
    except Exception:
        return None


def as_i32(u):
    return u - 0x100000000 if u >= 0x80000000 else u


def as_f32(u):
    import struct
    return struct.unpack("<f", struct.pack("<I", u))[0]


def snapshot(rd, addrs):
    try:
        vals = rd.read_u32(addrs)
    except Exception:
        return [None] * len(addrs)
    return [int(v) & 0xFFFFFFFF for v in vals]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addrs", default="")
    ap.add_argument("--rounds", type=int, default=2,
                    help="4→3→4 循环次数")
    args = ap.parse_args()

    if not args.addrs:
        print("!! 需要 --addrs")
        return 1
    addrs = [int(x, 16) for x in args.addrs.split(",") if x.strip()]

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("!! 读不到状态")
        return 1
    kb = int(st["self"]["addr"], 16) - 0x18
    rd = S.reader()
    print("pid %s  self base 0x%x" % (st["pid"], kb))
    print("验证 %d 个地址，%d 轮" % (len(addrs), args.rounds), flush=True)

    act = nrtnet.ActClient()
    hist = []          # [(lit, [values])]
    try:
        if not reset_and_heal(act) or not hit_to_4(act):
            print("!! 状态不健康")
            return 1
        hist.append((nlit(), snapshot(rd, addrs)))
        print("  [4] lit=%d %s" % (nlit(), [as_i32(v) if v is not None else None for v in hist[-1][1]]), flush=True)

        for r in range(args.rounds):
            if not sub_to_3(act):
                print("  !! 替身失败（lit=%d）" % nlit())
                break
            time.sleep(0.45)
            hist.append((nlit(), snapshot(rd, addrs)))
            print("  [3] lit=%d %s" % (nlit(), [as_i32(v) if v is not None else None for v in hist[-1][1]]), flush=True)

            if not hit_to_4(act):
                print("  !! 命中回满失败（lit=%d）" % nlit())
                break
            time.sleep(0.6)
            hist.append((nlit(), snapshot(rd, addrs)))
            print("  [4] lit=%d %s" % (nlit(), [as_i32(v) if v is not None else None for v in hist[-1][1]]), flush=True)
    finally:
        act.close()

    print("\n=== 分析 ===")
    if len(hist) < 4:
        print("采样点不足（%d），无法判定" % len(hist))
        return 1

    ok_list = []
    for k, addr in enumerate(addrs):
        seq = []
        lits = []
        good = True
        mapping = {}
        for lit, vals in hist:
            v = vals[k]
            if v is None:
                good = False
                break
            iv = as_i32(v)
            seq.append(iv)
            lits.append(lit)
            if lit in mapping and mapping[lit] != iv:
                good = False
            mapping[lit] = iv
        # 要求：不同 lit 对应不同值（单射）
        if good and len(set(mapping.values())) == len(mapping) and len(mapping) >= 2:
            ok_list.append((addr, mapping, seq))

    if not ok_list:
        print("没有地址与视觉点数一一对应：")
        for k, addr in enumerate(addrs):
            seq = [as_i32(vals[k]) if vals[k] is not None else None for _, vals in hist]
            print("   0x%x  %s" % (addr, seq))
        return 1

    print("与视觉点数一一对应的地址：")
    for addr, mapping, seq in ok_list:
        print("   ★ 0x%x  映射 %s   序列 %s   (%+d)" % (
            addr, {k: v for k, v in sorted(mapping.items())}, seq, addr - kb))
    return 0


if __name__ == "__main__":
    sys.exit(main())
