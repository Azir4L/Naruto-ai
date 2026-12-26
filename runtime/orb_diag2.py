#!/usr/bin/env python
"""
orb_diag2.py —— 诊断：切换「无尽火力」时，fighter 段里到底有什么在变？

背景：`orb_inffire.py` 的三趟定值 `int32 3→4→3` 在 fighter 段得 0 个候选。
说明奥义点在这个段里**不是 int32**，或者根本不是单值。

本脚本不去猜形态，只回答一个问题：
    「无尽火力 ON 那一刻，段内哪些 int32 从 X 变成 Y？」

输出 (X,Y) 变化对的出现次数排行。如果奥义点真是 3→4，
排行榜里一定有一条 3→4 的（或者 4→x 之类），并给出它的地址。
"""
import collections
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import panel as P
from orb_full3 import rw_segments, read_seg


def i32(b):
    return np.frombuffer(b, dtype='<i4')


def main():
    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = [(l, h) for l, h in rw_segments(pid) if l <= sb < h or l <= ob < h]
    print("pid %s  段 %d / %.1f MB" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    # 确保无尽火力是关的，并记录当前 orbs
    if P.switch_value(P.SW_INF_FIRE) > 0.05:
        P.set_switch(P.SW_INF_FIRE, False)
    o0 = F.state()["orbs"]
    print("orbs=%d（无尽火力关）" % o0, flush=True)
    A = [read_seg(lo, hi, rd) for lo, hi in segs]

    P.set_switch(P.SW_INF_FIRE, True)
    t0 = time.time()
    while F.state()["orbs"] != 4 and time.time() - t0 < 6:
        time.sleep(0.1)
    o1 = F.state()["orbs"]
    print("orbs=%d（无尽火力开）" % o1, flush=True)
    B = [read_seg(lo, hi, rd) for lo, hi in segs]
    P.set_switch(P.SW_INF_FIRE, False)

    print("\n=== 变化对排行（只统计 |值| < 10000 的小整数）===")
    cnt = collections.Counter()
    samples = {}
    for si, (lo, hi) in enumerate(segs):
        a, b = i32(A[si]), i32(B[si])
        n = min(len(a), len(b))
        d = np.nonzero(a[:n] != b[:n])[0]
        if not len(d):
            continue
        av, bv = a[d], b[d]
        # 只保留两侧都是小整数（排除指针/大数/垃圾）
        m = (np.abs(av) < 10000) & (np.abs(bv) < 10000)
        d, av, bv = d[m], av[m], bv[m]
        for k in range(len(d)):
            key = (int(av[k]), int(bv[k]))
            cnt[key] += 1
            if key not in samples:
                samples[key] = lo + int(d[k]) * 4
        # 统计两个快照之间值完全没变的小整数总数，作为分母参考
    print("小整数变化对共 %d 种" % len(cnt))
    for (x, y), c in cnt.most_common(30):
        addr = samples[(x, y)]
        tag = ""
        if abs(addr - sb) < 0x100000:
            tag = " self%+d" % (addr - sb)
        elif abs(addr - ob) < 0x100000:
            tag = " opp%+d" % (addr - ob)
        print("   %6d → %-6d  × %-7d  例 0x%x%s" % (x, y, c, addr, tag))

    # 重点：直接找 3→4
    print("\n=== 3→4 的地址 ===")
    hit = 0
    for si, (lo, hi) in enumerate(segs):
        a, b = i32(A[si]), i32(B[si])
        n = min(len(a), len(b))
        idx = np.nonzero((a[:n] == 3) & (b[:n] == 4))[0]
        for i in idx:
            addr = lo + int(i) * 4
            print("   0x%x" % addr)
            hit += 1
            if hit >= 40:
                print("   …")
                break
        if hit >= 40:
            break
    print("   共 %d 个" % hit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
