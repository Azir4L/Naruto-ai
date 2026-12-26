#!/usr/bin/env python
"""
orb_opp_scan.py —— 用「面板奥义把敌方奥义点 4→0」做全 rw 段静态差分

为什么这次判据干净
------------------
`orb_full3/orb_diag` 想抓我方奥义点，但「替身」必须先受击、必须开「敌人攻击」，
整个 Lua 堆都在动，3 趟定值只剩 0→1→0 的噪声。

而面板「奥义」按钮消耗的是**敌方**奥义点：
  * 我方完全不受影响（不用受击、不用连点）
  * 一次点击 4 → 0，跳变幅度大
  * 期间游戏基本静止

于是判据变成：全 rw 段里 `int32 == 3 或 4` 的槽，在敌方归零后变成 `0`，
且 self 侧同值槽**没有**跟着变。这一发下来候选应该在个位数。

用法
----
    py orb_opp_scan.py
    py orb_opp_scan.py --max-seg-mb 200 --top 40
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
import panel as P
import relaunch as R
from orb_full3 import rw_segments, read_seg, read_bits
from orb_pair import enemy_orbs_fast

BITS_A = np.array([3, 4], dtype=np.int32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-seg-mb", type=int, default=0)
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("!! 读不到状态")
        return 1
    pid = int(st["pid"])
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    rd = S.reader()

    segs = rw_segments(pid)
    if args.max_seg_mb:
        segs = [(l, h) for l, h in segs if (h - l) <= args.max_seg_mb * 1024 * 1024]
    print("pid %s  self 0x%x  opp 0x%x  rw %d 段 / %.1f MB" % (
        pid, sb, ob, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    # ---- 复位，确保双方满点 ----
    R.tap(*P.HUD_RESET, wait=1.2)
    ea = enemy_orbs_fast()
    print("  敌方 orbs(A) = %d" % ea, flush=True)
    if ea < 3:
        print("!! 敌方奥义点不是满的，先复位")
        return 1

    # ---- A 趟 ----
    t0 = time.time()
    store = []
    n0 = 0
    for lo, hi in segs:
        buf = read_seg(lo, hi, rd)
        a32 = np.frombuffer(buf, dtype=np.int32)
        idx = np.nonzero(np.isin(a32, BITS_A))[0].astype(np.int64)
        if len(idx):
            store.append((lo, hi, idx, a32[idx].copy()))
            n0 += len(idx)
    print("[A] int32∈{3,4} 共 %d 个   %.1f s" % (n0, time.time() - t0), flush=True)

    # ---- 敌方奥义点归零 ----
    R.tap(*P.OPEN, wait=0.9)
    R.tap(*P.BTN_ULT, wait=0.9)
    R.tap(*P.CLOSE, wait=0.8)
    time.sleep(1.0)
    eb = enemy_orbs_fast()
    print("[B] 敌方 orbs = %d" % eb, flush=True)
    if eb >= ea:
        print("!! 敌方奥义点没降")
        return 1

    # ---- B 趟：只验 A 的地址 ----
    t0 = time.time()
    zeroed = []
    for lo, hi, idx, va in store:
        vb = read_bits(lo, idx, rd)
        hit = (vb == 0) & (va != 0)
        if hit.any():
            for o, a in zip(idx[hit], va[hit]):
                zeroed.append((lo + int(o) * 4, int(a)))
    print("    归零的 %d 个   %.1f s" % (len(zeroed), time.time() - t0), flush=True)

    # ---- C 趟：复位回 4，确认回到原值 ----
    R.tap(*P.HUD_RESET, wait=1.2)
    time.sleep(0.6)
    ec = enemy_orbs_fast()
    print("[C] 敌方 orbs = %d" % ec, flush=True)

    final = []
    addrs = [a for a, _ in zeroed]
    if addrs:
        try:
            vals = rd.read_u32(addrs)
            vals = [int(v) & 0xFFFFFFFF for v in vals]
        except Exception:
            vals = [0] * len(addrs)
        for (a, va), vv in zip(zeroed, vals):
            iv = vv - 0x100000000 if vv >= 0x80000000 else vv
            if iv == va:
                final.append((a, va))

    print("\n=== 最终候选（4→0→4）%d 个 ===" % len(final))
    for a, va in final[:args.top]:
        tag = ""
        if abs(a - ob) < 0x10000:
            tag = "  opp 表 %+d" % (a - ob)
        elif abs(a - sb) < 0x10000:
            tag = "  self 表 %+d" % (a - sb)
        print("   ★ 0x%x   %d -> 0 -> %d%s" % (a, va, va, tag))
    if len(final) > args.top:
        print("   … 还有 %d 个" % (len(final) - args.top))

    out = os.path.join(HERE, "..", ".cap", "orb_opp.txt")
    with open(out, "w", encoding="utf-8") as f:
        for a, va in final:
            f.write("0x%x\t%d\n" % (a, va))
    print("\n已写出 %s" % out)
    return 0 if final else 1


if __name__ == "__main__":
    sys.exit(main())
