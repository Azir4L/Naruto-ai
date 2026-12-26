#!/usr/bin/env python
"""对称对比法：同一个 fighter 结构，self 与 opp 的「同偏移」字段逐一对比。

思路（比之前的差分强得多）：
  fighter table 是同一套结构，self/opp 两个实例的偏移完全一致（血量 +0x18/+0x20
  已证实）。那么「位置」一定是两者**取值不同**的字段之一。而大部分字段
  （等级、buff 标志、指向共享资源的指针）两边是**相同**的。

  于是：把 self base 与 opp base 各自的 0x600 字节读出来，逐槽对比，
  只报告「两边不同」的偏移 → 候选集立刻从百万级降到几十个。

再做一道筛：把数值按 float32 解释，要求 |v| < 20000（坐标量级）；
按 int32 解释，要求 1 < |v| < 2e6。

用法：py pos_pair.py [--len 0x600]
"""
import os
import sys
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先跑 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def _addr(v):
    if isinstance(v, int):
        return v
    s = str(v)
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def blk(rd, addr, n):
    res = rd.read_block(addr, n, chunk=256 * 1024)
    raw = res[0] if isinstance(res, tuple) else res
    return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--len", default="0x600")
    args = ap.parse_args()
    n = int(args.len, 16) if args.len.startswith("0x") else int(args.len)

    rd, pid = reader()
    rec = S.load()
    sb = _addr(rec["self_cur"]) - 0x18
    ob = _addr(rec["opp_cur"]) - 0x18
    print("pid %d  self %#x  opp %#x  gap %#x\n" % (pid, sb, ob, ob - sb))

    rs = blk(rd, sb, n)
    ro = blk(rd, ob, n)
    if not rs or not ro:
        raise SystemExit("读失败")

    fs = np.frombuffer(rs[:n // 4 * 4], dtype="<f4")
    fo = np.frombuffer(ro[:n // 4 * 4], dtype="<f4")
    is_ = np.frombuffer(rs[:n // 4 * 4], dtype="<i4")
    io_ = np.frombuffer(ro[:n // 4 * 4], dtype="<i4")

    diff_f, diff_i = [], []
    for k in range(len(fs)):
        off = k * 4
        if fs[k] != fo[k] and not (np.isnan(fs[k]) and np.isnan(fo[k])):
            if np.isfinite(fs[k]) and np.isfinite(fo[k]) and abs(fs[k]) < 20000 and abs(fo[k]) < 20000:
                diff_f.append((off, float(fs[k]), float(fo[k])))
        if is_[k] != io_[k] and 1 < abs(int(is_[k])) < 2000000 and 1 < abs(int(io_[k])) < 2000000:
            diff_i.append((off, int(is_[k]), int(io_[k])))

    print("=== float32 视图：self/opp 不同且量级合理 (%d 个) ===" % len(diff_f))
    for off, a, b in diff_f[:60]:
        print("   +%#06x   self=%14.5f   opp=%14.5f    Δ=%+.4f" % (off, a, b, b - a))

    print("\n=== int32 视图：self/opp 不同且量级合理 (%d 个) ===" % len(diff_i))
    for off, a, b in diff_i[:60]:
        print("   +%#06x   self=%14d   opp=%14d" % (off, a, b))

    # 相邻成对（位置通常是 x,y 相邻 4 字节）
    print("\n=== 相邻两槽都是 float 候选（可能是 x,y 对）===")
    have = set(o for o, _, _ in diff_f)
    pairs = []
    for off, a, b in diff_f:
        if (off + 4) in have:
            v = dict((o, (x, y)) for o, x, y in diff_f)
            pairs.append((off, a, b, v[off + 4][0], v[off + 4][1]))
    for off, ax, bx, ay, by in pairs:
        print("   +%#06x  self=(%.4f, %.4f)  opp=(%.4f, %.4f)" % (off, ax, ay, bx, by))
    if not pairs:
        print("   （无）")


if __name__ == "__main__":
    main()
