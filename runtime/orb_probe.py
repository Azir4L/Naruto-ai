#!/usr/bin/env python
"""
orb_probe.py —— 奥义点的内存差分定位（走 nrtread 常驻服务）

思路：
    奥义点是 0..4 的小整数。以前用「面板奥义」当变量，结果那 19 个候选跟的是
    **敌方**奥义点；现在有了可靠改变**我方**奥义点的手段：
        受击后点替身 (nrtact 索引 4) → 4 -> 3；复位 (1024,88) → 回到 4。
    所以差分变量换成替身。

    全内存扫太慢（nrtread 块读 0.9 MB/s），先按「fighter 表 / 已知敌方奥义表」两个
    窗口做快照差分，命中后再扩窗。

用法：
    py orb_probe.py --snap           只快照，报告窗口内 0..6 的分布
    py orb_probe.py --diff           快照 -> 替身 -> 再快照 -> 报告 4->3 的位置
    py orb_probe.py --watch A,B      盯住候选地址（配合 --reset 观察回 4）
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import relaunch as R
import orbs_hud as O
import panel as P

SELF_TABLE = 0x7893f0472000
OPP_TABLE = 0x78937a6b5000
ORB_TABLE = 0x78944b299dc0

BLOCK = 512


def snap(lo, size, reader=None):
    """把 [lo, lo+size) 读成 int32 数组。"""
    r = reader or nrtread.Reader()
    buf = bytearray(size)
    bad = 0
    n_blocks = (size + BLOCK - 1) // BLOCK
    t0 = time.time()
    for i in range(n_blocks):
        off = i * BLOCK
        n = min(BLOCK, size - off)
        try:
            b = r.block(lo + off, n)
        except Exception:
            bad += 1
            buf[off:off + n] = b"\xff" * n
            continue
        if len(b) != n:
            bad += 1
            buf[off:off + n] = b"\xff" * n
            continue
        buf[off:off + n] = b
    dt = time.time() - t0
    if reader is None:
        r.close()
    print("  snap %#x +%d MB  %.1fs  %.2f MB/s  bad=%d"
          % (lo, size >> 20, dt, (size / 1e6) / max(dt, 1e-6), bad))
    return np.frombuffer(bytes(buf), dtype="<i4")


def small_report(arr, lo, vmax=6):
    """报告窗口里 0..vmax 的位置（用于判断哪个窗口值得深挖）。"""
    m = (arr >= 0) & (arr <= vmax)
    idx = np.nonzero(m)[0]
    import collections
    c = collections.Counter(arr[idx].tolist())
    print("  小整数分布:", dict(sorted(c.items())))
    return idx


def diff_orb(reader, lo, size, label=""):
    print("[%s] 窗口 %#x .. %#x" % (label, lo, lo + size))
    a = snap(lo, size, reader)
    print("  我方奥义点", O.orbs(R.grab()))
    before = int(O.orbs(R.grab()))

    # 让它掉 1 点：开敌人攻击 -> 受击 -> 点替身
    P.set_switch(P.SW_ENEMY_ATK, True)
    time.sleep(2.2)
    from nrt_rollout import Act
    act = Act()
    act.tap("sub")
    time.sleep(0.9)
    act.close()
    P.set_switch(P.SW_ENEMY_ATK, False)
    after = int(O.orbs(R.grab()))
    print("  替身前后: %d -> %d" % (before, after))
    if after != before - 1:
        print("  !! 奥义点没掉，差分作废")
        return None

    b = snap(lo, size, reader)
    m = (a == before) & (b == after)
    idx = np.nonzero(m)[0]
    print("  [%d -> %d] 命中 %d 个位置" % (before, after, len(idx)))
    out = []
    for i in idx[:400]:
        out.append(lo + int(i) * 4)
    for ad in out[:80]:
        print("    %#x" % ad)
    return out


def watch(addrs, rounds=6, interval=0.5):
    r = nrtread.Reader()
    for k in range(rounds):
        vals = r.read_i32(addrs)
        print("  t=%d orbs=%d  %s" % (k, O.orbs(R.grab()),
                                      " ".join("%#x=%d" % (a, v) for a, v in zip(addrs, vals))))
        time.sleep(interval)
    r.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snap", action="store_true")
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--watch", default="")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--around", default="self")
    ap.add_argument("--lo", default="")
    ap.add_argument("--size-mb", type=int, default=8)
    args = ap.parse_args()

    r = nrtread.Reader()
    print("pid", r.pid())

    if args.reset:
        R.tap(*P.HUD_RESET)
        time.sleep(1.2)
        print("复位后 orbs", O.orbs(R.grab()))

    centers = {"self": SELF_TABLE, "opp": OPP_TABLE, "orb": ORB_TABLE}
    c = centers.get(args.around, SELF_TABLE)
    size = args.size_mb << 20
    lo = (c - size // 2) & ~0xFFF
    if args.lo:
        lo = int(args.lo, 0)

    if args.snap:
        arr = snap(lo, size, r)
        small_report(arr, lo)

    if args.diff:
        diff_orb(r, lo, size, args.around)

    if args.watch:
        addrs = [int(x, 0) for x in args.watch.split(",") if x.strip()]
        watch(addrs)

    r.close()


if __name__ == "__main__":
    main()
