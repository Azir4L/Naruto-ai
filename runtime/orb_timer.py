#!/usr/bin/env python
"""
orb_timer.py —— 奥义点 = 充能计时器（不是计数器）

实测发现（2026-11-03）
---------------------
打掉一颗奥义点后**不做任何操作**，静置：
    0.0s  orbs=3
   11.0s  orbs=3
   12.2s  orbs=4   ← 自己回来了

这解释了此前所有失败的根因：**奥义点会自动回充**。
`orb_cycle.py` 的四趟差分 A(4)→B(3)→C(4)→D(3) 之间隔着好几十秒，
A 趟和 C 趟虽然「点数都是 4」，但**内部计时器数值完全不同**，
于是 `A==C` 这条判据对真正的字段天然不成立 —— 只有噪声能通过。

新判据（计时器签名）
-------------------
打掉一颗后计时器从 0 开始单调涨到 1.0（然后那一颗点亮、计时器复位）：
    t=0.4s  →  v ≈ 0.03
    t=4.0s  →  v ≈ 0.33
    t=8.0s  →  v ≈ 0.66
要求：**三趟严格递增**、值域 [0, 1.3]、涨幅大致均匀。
这种「单调爬升 + 有界」的浮点，在游戏里只有计时器/进度条符合。

用法：
    py orb_timer.py --arena
    py orb_timer.py --all --max-mb 120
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


def f32(buf):
    return np.frombuffer(buf, dtype='<f4')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-mb", type=int, default=0)
    ap.add_argument("--top", type=int, default=40)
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
        # ---------- 打掉一颗，开始计时 ----------
        T.reset_full()
        if F.state()["orbs"] != 4:
            print("!! 起手不是 4 点")
            return 1
        if not T.sub_spam(act)[0]:
            print("!! 替身没触发")
            return 1
        for _ in range(8):
            if F.state()["orbs"] == 3:
                break
            time.sleep(0.2)
        if F.state()["orbs"] != 3:
            print("!! 没打到 3 点")
            return 1

        # ---------- 三趟采样：t≈0.4 / 4.5 / 8.5 ----------
        marks = []
        S0 = None
        t0 = time.time()
        for k, want in enumerate((0.4, 4.5, 8.5)):
            while time.time() - t0 < want:
                time.sleep(0.05)
            buf = [read_seg(lo, hi, rd) for lo, hi in segs]
            marks.append((time.time() - t0, buf))
            if k == 0:
                S0 = buf
            print("  [%d] t=%.2fs  orbs=%d" % (k, marks[-1][0], F.state()["orbs"]), flush=True)
            if F.state()["orbs"] != 3:
                print("  !! 期间回满了，采样作废")
                return 1

        # ---------- 判据：严格递增 + 有界 + 涨幅均匀 ----------
        hits = []
        for si, (lo, hi) in enumerate(segs):
            v = [f32(m[1][si]) for m in marks]
            n = min(len(x) for x in v)
            a, b, c = v[0][:n], v[1][:n], v[2][:n]
            ok = (a >= 0.0) & (a < 0.06)          # 起点很小
            ok &= (b > a + 0.15) & (b < 1.05)     # 一趟涨了不少
            ok &= (c > b + 0.15) & (c <= 1.30)    # 继续涨
            ok &= (c - a) > 0.35
            idx = np.nonzero(ok)[0]
            for i in idx:
                hits.append((lo + int(i) * 4, float(a[i]), float(b[i]), float(c[i])))

        print("\n=== 单调爬升的 float32：%d 个 ===" % len(hits))
        hits.sort(key=lambda r: -(r[3] - r[1]))
        for addr, a, b, c in hits[:args.top]:
            tag = ""
            if abs(addr - sb) < 0x100000:
                tag = "  self%+d" % (addr - sb)
            elif abs(addr - ob) < 0x100000:
                tag = "  opp%+d" % (addr - ob)
            print("   ★ 0x%x  %.4f → %.4f → %.4f%s" % (addr, a, b, c, tag))
        if len(hits) > args.top:
            print("   … 还有 %d 个" % (len(hits) - args.top))

        out = os.path.join(HERE, "..", ".cap", "orb_timer.json")
        with open(out, "w") as f:
            json.dump([[addr, a, b, c] for addr, a, b, c in hits], f)
        print("\n写出 %s" % out)
        return 0 if hits else 1
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
