#!/usr/bin/env python
"""
orb_tripass.py —— 奥义点三趟定值筛选（4 → 3 → 4，同一地址三次全中）

为什么这样做
------------
单趟 A→B 差分在本作里噪声极大：替身必须先「受击」才能按，所以采样期间
「敌人攻击」是开着的，整个 Lua 堆都在动（实测 153 MB 段里有上千个槽在变）。

但奥义点在 **4 → 3 → 4** 三个状态下必须**同一个地址**依次等于 4、3、4 ——
这个交叉约束足够把噪声压到个位数。

流程
----
    A: 复位到 4，快照整段
    开敌人攻击 → 连点替身直到掉点 → 关敌人攻击 → 等 0.4 s 稳定 → B 快照（应=3）
    打一技能把点打回 4 → 等 0.6 s 稳定 → C 快照（应=4）
    候选 = { addr : A[addr]==4 and B[addr]==3 and C[addr]==4 }

用法
----
    py orb_tripass.py
    py orb_tripass.py --lua-only     # 只认 Lua 整数 TValue 布局
"""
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
from orb_seg_scan import seg_of, read_seg, orbs_n, orbs_detail, sub_until_3, hit_until_4


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--lua-only", action="store_true",
                    help="只接受 [int32 v][int32 0] 布局")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    kb = int(st["self"]["addr"], 16) - 0x18
    lo, hi = seg_of(kb)
    rd = S.reader()
    print("fighter 段 0x%x-0x%x  (%.1f MB)  pid %s" % (
        lo, hi, (hi - lo) / 1048576.0, st["pid"]))

    act = nrtnet.ActClient()
    try:
        # ---- A: 4 ----
        R.tap(*P.HUD_RESET, wait=1.2)
        n = orbs_n()
        if n < 4:
            print("复位后不是 4（%d），先打回 4 …" % n)
            hit_until_4(act)
        print("[A] 奥义点 %d %s" % (orbs_n(), orbs_detail()))
        A, dtA = read_seg(lo, hi, rd)
        a = np.frombuffer(bytes(A), dtype=np.int32).copy()
        print("    %.1f MB / %.2f s，==4 的槽 %d 处" % (
            len(a) * 4 / 1048576.0, dtA, int((a == 4).sum())))

        # ---- B: 3 ----
        if not sub_until_3(act):
            print("!! 替身没生效，退出")
            return 1
        time.sleep(0.45)
        print("[B] 奥义点 %d %s" % (orbs_n(), orbs_detail()))
        B, dtB = read_seg(lo, hi, rd)
        b = np.frombuffer(bytes(B), dtype=np.int32).copy()

        # ---- C: 4 ----
        if not hit_until_4(act):
            print("!! 打不回 4，退出")
            return 1
        time.sleep(0.6)
        print("[C] 奥义点 %d %s" % (orbs_n(), orbs_detail()))
        C, dtC = read_seg(lo, hi, rd)
        c = np.frombuffer(bytes(C), dtype=np.int32).copy()

        # ---- 交集 ----
        n = min(len(a), len(b), len(c))
        mask = (a[:n] == 4) & (b[:n] == 3) & (c[:n] == 4)
        idx = np.nonzero(mask)[0]
        print("\n4→3→4 全中：%d 个 int32 槽" % len(idx))

        if args.lua_only:
            keep = [i for i in idx if i + 1 < n and a[i + 1] == 0 and b[i + 1] == 0 and c[i + 1] == 0]
            print("  其中 Lua TValue 布局（下一个 int32 == 0）：%d 个" % len(keep))
            idx = keep

        for i in sorted(idx)[:args.top]:
            addr = lo + int(i) * 4
            print("   ★ 0x%x   (self base %+d 字节)" % (addr, addr - kb))
        if len(idx) > args.top:
            print("   … 还有 %d 个" % (len(idx) - args.top))
        return 0
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
