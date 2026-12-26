#!/usr/bin/env python
"""
orb_cycle.py —— 奥义点 4→3→4→3 四趟「字节级」循环差分

为什么这次能成
--------------
前面失败的所有扫描都有同一个毛病：**只在 int32/int16/int8 的整齐对齐上找**
（`np.frombuffer(buf, dtype=np.int32)`），而且**只做两趟差分**（4→3），
于是任何「同值不同位置」的字段都被噪声淹没。

这次：
  * **字节级**比较，不假设任何对齐与字宽 —— `A != B` 就是 `A != B`，一个字节也算
  * **四趟**：A(4) → B(3) → C(4) → D(3)
  * 判据 `A==C && B==D && A!=B` —— 这条要求「跟着奥义点来回摆」，
    动画/冷却/计时器/特效全都通不过（它们不会精确回到原值再重复一次）

每趟 91.6 MB / 1.5 s，四趟加动作约 30 s。

用法：
    py orb_cycle.py --arena             # fighter 所在段
    py orb_cycle.py --all --max-mb 200  # 全 rw 段（限最大 200MB）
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
from orb_full3 import rw_segments, read_seg


def snap(segs, rd):
    return [read_seg(lo, hi, rd) for lo, hi in segs]


def to_3(act, tries=4):
    import orb_sub_test as T
    for i in range(tries):
        st = T.reset_full()
        if st["hp_self"] <= 0.5:
            time.sleep(1.0)
            continue
        T.sub_spam(act)
        for _ in range(6):
            if F.state()["orbs"] == 3:
                return True
            time.sleep(0.25)
    return False


def to_4(act, tries=8):
    for _ in range(tries):
        P.summon_enemy()
        act.send("tap 1")
        time.sleep(1.4)
        if F.state()["orbs"] == 4:
            return True
    return False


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
    if not segs:
        print("!! 没有可用段")
        return 1

    act = nrtnet.ActClient()
    try:
        R.tap(*P.HUD_RESET, wait=1.5)
        if not to_4(act):
            print("!! 起手没能到 4 点")
            return 1
        t0 = time.time()
        A = snap(segs, rd)
        print("[A] orbs=%d  %.1f s" % (F.state()["orbs"], time.time() - t0), flush=True)

        if not to_3(act):
            print("!! 没能到 3 点")
            return 1
        t0 = time.time()
        B = snap(segs, rd)
        print("[B] orbs=%d  %.1f s" % (F.state()["orbs"], time.time() - t0), flush=True)

        if not to_4(act):
            print("!! 没能回到 4 点")
            return 1
        t0 = time.time()
        C = snap(segs, rd)
        print("[C] orbs=%d  %.1f s" % (F.state()["orbs"], time.time() - t0), flush=True)

        if not to_3(act):
            print("!! 第二轮没能到 3 点")
            return 1
        t0 = time.time()
        D = snap(segs, rd)
        print("[D] orbs=%d  %.1f s" % (F.state()["orbs"], time.time() - t0), flush=True)

        # ---- 逐段字节级判据 ----
        final = []
        for si, (lo, hi) in enumerate(segs):
            a = np.frombuffer(A[si], dtype=np.uint8).astype(np.int16)
            b = np.frombuffer(B[si], dtype=np.uint8).astype(np.int16)
            c = np.frombuffer(C[si], dtype=np.uint8).astype(np.int16)
            d = np.frombuffer(D[si], dtype=np.uint8).astype(np.int16)
            # 1) 来回摆：A==C 且 B==D 且 A!=B
            m = (a == c) & (b == d) & (a != b)
            # 2) 物理约束：两态相差恰好 1（计数器），且较小态 <= 4
            m &= np.abs(a - b) == 1
            m &= np.minimum(a, b) <= 4
            idx = np.nonzero(m)[0]
            if len(idx):
                final.extend((lo + int(i), int(a[i]), int(b[i])) for i in idx)
            print("  段 0x%x..0x%x  %d 字节命中" % (lo, hi, len(idx)), flush=True)

        print("\n=== A==C & B==D & A!=B  共 %d 个字节 ===" % len(final))

        # 聚簇：相邻字节（<=8）合成一条
        clusters = []
        for addr, va, vb in sorted(final):
            if clusters and addr - clusters[-1][-1][0] <= 8:
                clusters[-1].append((addr, va, vb))
            else:
                clusters.append([(addr, va, vb)])

        print("   聚成 %d 簇" % len(clusters))
        for cl in clusters[:args.top]:
            addr0 = cl[0][0]
            vals = " ".join("%02x>%02x" % (v[1], v[2]) for v in cl[:8])
            tag = ""
            if abs(addr0 - sb) < 0x100000:
                tag = "  self%+d" % (addr0 - sb)
            elif abs(addr0 - ob) < 0x100000:
                tag = "  opp%+d" % (addr0 - ob)
            print("   ★ 0x%x  [%d 字节] %s%s" % (addr0, len(cl), vals, tag))
        if len(clusters) > args.top:
            print("   … 还有 %d 簇" % (len(clusters) - args.top))

        out = os.path.join(HERE, "..", ".cap", "orb_cycle.json")
        with open(out, "w") as f:
            json.dump([[addr0, len(cl)] for cl, addr0 in
                       ((cl, cl[0][0]) for cl in clusters)], f)
        print("写出 %s" % out)
        return 0 if clusters else 1
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
