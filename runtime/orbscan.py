#!/usr/bin/env python
"""
orbscan.py —— 奥义点内存定位（分段块扫 + 内存翻页差分）

为什么这么做：
    - nrtread 的 W 命令单次上限 512 字节、0.9 MB/s，扫 3 GB 要一小时。
    - 奥义点是 0..4 的 int32，而且**在复位前后会变**（4 -> 3 -> 4），
      但对象可能被重建 → 不能在「复位前后」比较绝对地址。
    - 所以用**内存翻页差分**：连续做 N 次「复位(→4) / 替身(→3)」，
      每次变化后立刻对窗口内所有「值 ∈ [0,4]」的位置记录值序列，
      最后只留「序列完全跟随 4/3 交替」的地址。

用法：
    py orbscan.py --seg 0x7893f0200000:0x7893f1400000 --cycles 3
    py orbscan.py --seg-limit 8 --cycles 2          # 只扫最大的 8 个 rw 段
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import relaunch as R
import orbs_hud as O
import panel as P

BLOCK = 512


def rw_segments(pid):
    out = R.su("cat /proc/%d/maps" % pid).stdout
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2:
            continue
        perm = p[1]
        if not perm.startswith("rw"):
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        out_of_range = False
        for s in p:
            if s.startswith("/") and s not in ("[anon]",):
                out_of_range = True
                break
        rows.append((lo, hi, p[5] if len(p) > 5 else ""))
    rows.sort(key=lambda r: r[0] - r[1])
    return rows


def read_seg(reader, lo, hi, keep_bad=True):
    """块读一段，返回 (int32 数组, bad 块数)。"""
    size = hi - lo
    buf = bytearray(size)
    bad = 0
    for off in range(0, size, BLOCK):
        n = min(BLOCK, size - off)
        try:
            b = reader.block(lo + off, n)
            if len(b) == n:
                buf[off:off + n] = b
                continue
        except Exception:
            pass
        bad += 1
        buf[off:off + n] = b"\xff" * n
    import numpy as np
    return np.frombuffer(bytes(buf), dtype="<i4"), bad


def small_mask(arr, vmax=6):
    import numpy as np
    return (arr >= 0) & (arr <= vmax)


def run(seg_lo, seg_hi, cycles, reader, verbose=True):
    import numpy as np
    n_words = (seg_hi - seg_lo) // 4
    print("[割] %#x..%#x  %.1f MB" % (seg_lo, seg_hi, (seg_hi - seg_lo) / 1e6))

    # ---- 状态 A：复位到 4
    R.tap(*P.HUD_RESET)
    time.sleep(1.0)
    oa = int(O.orbs(R.grab()))
    print("  状态 A 奥义点 = %d" % oa)
    if oa != 4:
        R.tap(*P.HUD_RESET)
        time.sleep(1.5)
        oa = int(O.orbs(R.grab()))
        print("  重试后 = %d" % oa)
    arrA, badA = read_seg(reader, seg_lo, seg_hi)
    print("  读到 A   bad=%d" % badA)
    cand = np.nonzero(small_mask(arrA))[0].astype(np.int64)
    print("  A 里 0..6 的位置: %d" % cand.size)

    # ---- 状态 B：替身掉 1 点
    from nrt_rollout import Act
    act = Act()
    P.set_switch(P.SW_ENEMY_ATK, True)
    time.sleep(2.4)
    act.tap("sub")
    time.sleep(0.9)
    P.set_switch(P.SW_ENEMY_ATK, False)
    ob = int(O.orbs(R.grab()))
    print("  状态 B 奥义点 = %d" % ob)
    if ob != oa - 1:
        print("  !! 没掉点，退出")
        act.close()
        return None
    arrB, badB = read_seg(reader, seg_lo, seg_hi)
    print("  读到 B   bad=%d" % badB)

    keep = cand[arrA[cand] == oa]
    keep = keep[arrB[keep] == ob]
    print("  [%d->%d] 存活 %d" % (oa, ob, keep.size))
    if keep.size == 0:
        act.close()
        return np.array([], dtype=np.int64)

    # ---- 更多循环：复位回 4 → 替身 3 → 只留跟着变的
    for k in range(cycles - 1):
        R.tap(*P.HUD_RESET)
        time.sleep(1.1)
        o = int(O.orbs(R.grab()))
        arrX, _ = read_seg(reader, seg_lo, seg_hi)
        keep = keep[arrX[keep] == o]
        print("  cycle%d 复位 o=%d -> %d" % (k, o, keep.size))
        if keep.size == 0:
            break

        P.set_switch(P.SW_ENEMY_ATK, True)
        time.sleep(2.4)
        act.tap("sub")
        time.sleep(0.9)
        P.set_switch(P.SW_ENEMY_ATK, False)
        o2 = int(O.orbs(R.grab()))
        arrY, _ = read_seg(reader, seg_lo, seg_hi)
        keep = keep[arrY[keep] == o2]
        print("  cycle%d 替身 o=%d -> %d" % (k, o2, keep.size))
        if keep.size == 0:
            break

    act.close()
    addrs = [seg_lo + int(i) * 4 for i in keep]
    if verbose:
        for a in addrs[:120]:
            print("    %#x" % a)
    print("  最终 %d 个候选" % len(addrs))
    return addrs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", default="")
    ap.add_argument("--seg-limit", type=int, default=0)
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    r = nrtread.Reader()
    pid = r.pid()
    print("pid", pid)
    print("orbs now", O.orbs(R.grab()))

    if args.seg:
        lo, hi = [int(x, 0) for x in args.seg.split(":")]
        segs = [(lo, hi, "")]
    else:
        segs = rw_segments(pid)
        print("rw 段 %d 个, 总 %.1f MB"
              % (len(segs), sum(h - l for l, h, _ in segs) / 1e6))
        if args.seg_limit:
            segs = segs[:args.seg_limit]

    all_addrs = []
    for i, (lo, hi, name) in enumerate(segs):
        print("== 段 %d/%d %#x-%#x %.1f MB %s" % (i + 1, len(segs), lo, hi, (hi - lo) / 1e6, name))
        if hi - lo > 400 << 20:
            print("  段太大，跳过（先按 --seg 单独扫）")
            continue
        got = run(lo, hi, args.cycles, r)
        if got:
            all_addrs.extend(got)

    print("总计 %d 个候选" % len(all_addrs))
    if args.out and all_addrs:
        with open(args.out, "w") as f:
            for a in all_addrs:
                f.write("%#x\n" % a)
        print("写入", args.out)
    r.close()


if __name__ == "__main__":
    main()
