#!/usr/bin/env python
"""
orb_diag.py —— 奥义点诊断：把 fighter 段里「随奥义点变化」的槽全部列出来看

A 趟（点=4）：收集所有小整数槽 |int32| <= SMALL
B 趟（点=3）：只要值变了、且新值仍小
C 趟（打回 4）：只要值回到 A

三趟都列出 a/b/c 的实际值，便于人工判断到底是哪一种表示
（4→3→4、0→1→0、15→7→15、或者根本没回来）。

用法
----
    py orb_diag.py                # fighter 所在段
    py orb_diag.py --full         # 全 rw 段（慢，约 70 s/趟）
    py orb_diag.py --top 80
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
from orb_full3 import (rw_segments, read_seg, read_bits, dots, nlit, hp_self,
                       reset_and_heal, hit_to_4, sub_to_3, fmt)

SMALL = 16


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--top", type=int, default=80)
    ap.add_argument("--small", type=int, default=SMALL)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("!! 读不到状态")
        return 1
    pid = int(st["pid"])
    kb = int(st["self"]["addr"], 16) - 0x18
    rd = S.reader()
    segs = rw_segments(pid)
    if not args.full:
        segs = [(l, h) for l, h in segs if l <= kb < h]
    print("pid %s  self base 0x%x  段 %d 个 / %.1f MB" % (
        pid, kb, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    act = nrtnet.ActClient()
    try:
        if not reset_and_heal(act) or not hit_to_4(act):
            print("!! 状态不健康")
            return 1
        print("[A] 点 %d %s" % (nlit(), dots()), flush=True)

        store = []
        n0 = 0
        t0 = time.time()
        for lo, hi in segs:
            buf = read_seg(lo, hi, rd)
            a32 = np.frombuffer(buf, dtype=np.int32)
            idx = np.nonzero(np.abs(a32) <= args.small)[0].astype(np.int64)
            if len(idx):
                store.append((lo, hi, idx, a32[idx].copy()))
                n0 += len(idx)
        print("    小整数槽 %d 个  %.1f s" % (n0, time.time() - t0), flush=True)

        if not sub_to_3(act):
            print("!! 替身没把点打到 3（当前 %d %s）" % (nlit(), dots()))
            return 1
        time.sleep(0.45)
        print("[B] 点 %d %s" % (nlit(), dots()), flush=True)

        kept = []
        for lo, hi, idx, va in store:
            vb = read_bits(lo, idx, rd)
            ch = (vb != va) & (np.abs(vb) <= args.small)
            if ch.any():
                kept.append((lo, hi, idx[ch], va[ch], vb[ch]))
        nb = sum(len(x[2]) for x in kept)
        print("    变化且仍小 %d 个" % nb, flush=True)

        if not hit_to_4(act):
            print("!! 打不回 4（当前 %d %s）" % (nlit(), dots()))
            return 1
        time.sleep(0.6)
        print("[C] 点 %d %s" % (nlit(), dots()), flush=True)

        rows = []
        for lo, hi, idx, va, vb in kept:
            vc = read_bits(lo, idx, rd)
            for k in range(len(idx)):
                rows.append((lo + int(idx[k]) * 4, int(va[k]), int(vb[k]), int(vc[k])))
        back = [r for r in rows if r[3] == r[1] and r[3] != r[2]]
        print("\n变化 %d 个，其中回到 A 的 %d 个" % (len(rows), len(back)), flush=True)

        if back:
            print("\n=== 回到 A（强候选）===")
            for addr, a, b, c in back[:args.top]:
                print("   ★ 0x%x   %d -> %d -> %d  (%+d)" % (addr, a, b, c, addr - kb))
        else:
            print("\n=== 全部变化槽（前 %d，看表示形式）===" % args.top)
            rows.sort(key=lambda r: abs(r[1] - r[2]))
            for addr, a, b, c in rows[:args.top]:
                print("   0x%x   %d -> %d -> %d  (%+d)" % (addr, a, b, c, addr - kb))
        return 0
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
