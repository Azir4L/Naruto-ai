#!/usr/bin/env python
"""
orb_final.py —— 奥义点内存定位的收官尝试（利用「12 秒回充」当天然第二信号）

此前失败的根因（现已查明）
-------------------------
打掉一颗奥义点后**它会自己回满**（实测 12.2 s）。
所以任何跨 30 秒以上的三趟/四趟差分（A=4 → B=3 → C=4 → D=3）
对真正的字段天然不成立：A 趟和 C 趟虽然都是「4 颗亮」，但内部状态早已不同。

新判据（两条互补，都在回充窗口内完成）
-------------------------------------
1. **快速两趟**：A(4) → 替身 → B(3)，全程 < 8 s。只要 int32 `4 → 3`。
2. **回充验证**：静置到 orbs 自己回到 4，再读一次 → 同一地址必须变回 4。
   这个「3 → 4」由游戏自己驱动，不经过我的任何操作，是极强的因果证据。

用法：
    py orb_final.py --arena
    py orb_final.py --all --max-mb 150
"""
import argparse
import json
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
import nrtnet
import orb_sub_test as T
from orb_full3 import rw_segments, read_seg


def i32(buf):
    return np.frombuffer(buf, dtype='<i4')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-mb", type=int, default=0)
    ap.add_argument("--top", type=int, default=60)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = rw_segments(pid)
    if args.arena or not args.all:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
    elif args.max_mb:
        segs = [(l, h) for l, h in segs if (h - l) <= args.max_mb * 1048576]
    print("pid %s  段 %d 个 / %.1f MB" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    act = nrtnet.ActClient()
    try:
        # ================= 1. 快速两趟 =================
        T.reset_full()
        if F.state()["orbs"] != 4:
            print("!! 起手不是 4")
            return 1
        t0 = time.time()
        A = [read_seg(lo, hi, rd) for lo, hi in segs]
        print("[A] orbs=4  %.1f s" % (time.time() - t0), flush=True)

        if not T.sub_spam(act)[0]:
            print("!! 替身没触发")
            return 1
        for _ in range(8):
            if F.state()["orbs"] == 3:
                break
            time.sleep(0.2)
        if F.state()["orbs"] != 3:
            print("!! 没到 3 点")
            return 1
        t0 = time.time()
        cons = [read_seg(lo, hi, rd) for lo, hi in segs]
        print("[B] orbs=3  %.1f s  （累计 %.1f s，回充窗口 12 s 内）" % (
            time.time() - t0, time.time() - t0), flush=True)

        # int32 `==4 → ==3`
        cands = []
        for si, (lo, hi) in enumerate(segs):
            a = i32(A[si])
            b = i32(cons[si])
            n = min(len(a), len(b))
            idx = np.nonzero((a[:n] == 4) & (b[:n] == 3))[0]
            for i in idx:
                cands.append((lo + int(i) * 4, int(a[i]), int(b[i])))
        print("\n[两趟] int32 4→3 候选 %d 个" % len(cands), flush=True)

        # 加一条：附近（±16 字节内）不应有「连续 8 个以上递增小整数」，排除数组/表
        keep = []
        for addr, va, vb in cands:
            si = next((k for k, (lo, hi) in enumerate(segs) if lo <= addr < hi), None)
            if si is None:
                continue
            lo = segs[si][0]
            arr = i32(A[si])
            base_i = (addr - lo) // 4
            ctx = arr[max(0, base_i - 4): base_i + 5]
            if len(ctx) >= 9 and np.all(np.diff(ctx) == 1):
                continue                      # 递增序列，丢掉
            keep.append((addr, va, vb))
        print("[过滤] 去掉递增序列后 %d 个" % len(keep), flush=True)

        if not keep:
            print("!! 无候选")
            return 1

        # ================= 2. 等回充，验证 3→4 =================
        print("\n等奥义点自己回满（最多 20 s）…", flush=True)
        t0 = time.time()
        while time.time() - t0 < 20.0:
            if F.state()["orbs"] == 4:
                break
            time.sleep(0.4)
        lit = F.state()["orbs"]
        print("  回充到 orbs=%d  用时 %.1f s" % (lit, time.time() - t0), flush=True)
        if lit != 4:
            print("!! 没回满，回充验证跳过（只保留两趟结果）")
            final = keep
            verified = False
        else:
            t0 = time.time()
            after = [read_seg(lo, hi, rd) for lo, hi in segs]
            print("[C] 采样 %.1f s" % (time.time() - t0), flush=True)
            final = []
            for addr, va, vb in keep:
                si = next((k for k, (lo, hi) in enumerate(segs) if lo <= addr < hi), None)
                if si is None:
                    continue
                arr = i32(after[si])
                i = (addr - segs[si][0]) // 4
                if 0 <= i < len(arr) and int(arr[i]) == 4:
                    final.append((addr, va, vb, int(arr[i])))
            verified = True

        print("\n=== 最终 %d 个（回充验证=%s）===" % (len(final), verified))
        for row in final[:args.top]:
            addr = row[0]
            seq = " → ".join(str(x) for x in row[1:])
            tag = ""
            if abs(addr - sb) < 0x100000:
                tag = "  self%+d" % (addr - sb)
            elif abs(addr - ob) < 0x100000:
                tag = "  opp%+d" % (addr - ob)
            print("   ★ 0x%x   %s%s" % (addr, seq, tag))
        if len(final) > args.top:
            print("   … 还有 %d 个" % (len(final) - args.top))

        out = os.path.join(HERE, "..", ".cap", "orb_final.json")
        with open(out, "w") as f:
            json.dump([list(r) for r in final], f)
        print("\n写出 %s" % out)
        return 0 if final else 1
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
