# -*- coding: utf-8 -*-
"""标定 9 槽结构到旧坐标约定 (x, h, v) 的映射。

旧约定（pos_live.py 文档）：
    y = (v + h)/sqrt2 , z = (v - h)/sqrt2
    grd()   = sqrt(dx^2 + dv^2)        水平距离
    height  = h                         离地高度，站立 ≈ 0

本脚本同时读 9 槽并走 S / 跳，检查哪一组 (slot_i, slot_j) 满足：
    * 站立时两值相等（h=0）
    * 走 S 时两值同向等量变化（只有 v 变）
    * 跳/被打时两值反向变化（h 变）

用法：cd runtime && py -u ../prog/calib_yz.py [--sec 3]
"""
import argparse
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))

import nrtread
import tf_dd
import nrtnet

SQ2 = math.sqrt(2.0)


def slots9(rd, addr, n=9):
    ws = []
    for k in range(n):
        b = addr + k * 16
        ws += [b + 4, b]
    v = rd.read_i32(ws)
    out = []
    for k in range(n):
        hi, lo = v[2 * k], v[2 * k + 1] & 0xFFFFFFFF
        out.append(hi + lo / 4294967296.0)
    return out


def snap(rd, st, ot):
    s = slots9(rd, st)
    o = slots9(rd, ot)
    return s, o


def dsc(a, b):
    return " ".join("%+.3f" % (y - x) for x, y in zip(a, b))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sec", type=float, default=2.6)
    a = ap.parse_args()
    rd = nrtread.open_reader()
    st, ot = tf_dd.addrs()
    act = nrtnet.ActClient()
    act.send("reset")

    s0, o0 = snap(rd, st, ot)
    print("[base] self :", " ".join("%7.3f" % x for x in s0))
    print("[base] opp  :", " ".join("%7.3f" % x for x in o0))

    for name, cmd in (("move 4 (S)", "move 4"), ("move 0 (N)", "move 0"),
                      ("move 2 (E)", "move 2"), ("move 6 (W)", "move 6")):
        act.send("reset")
        time.sleep(0.4)
        b0, _ = snap(rd, st, ot)
        act.send(cmd)
        time.sleep(a.sec)
        b1, _ = snap(rd, st, ot)
        act.send("move 8")
        act.send("reset")
        time.sleep(0.5)
        print("[%s] delta self: %s" % (name, dsc(b0, b1)))

    # 跳：普攻/技能会产生高度
    act.send("reset")
    time.sleep(0.4)
    c0, _ = snap(rd, st, ot)
    act.send("act1 9")
    best = None
    t0 = time.time()
    while time.time() - t0 < 2.4:
        c1, _ = snap(rd, st, ot)
        d = abs(c1[1] - c1[2]) + abs(c1[4]) + abs(c1[7])
        if best is None or d > best[0]:
            best = (d, c1)
        time.sleep(0.05)
    print("[attack peak] self: %s" % " ".join("%7.3f" % x for x in best[1]))
    print("[attack delta]      %s" % dsc(c0, best[1]))
    c = best[1]
    h = (c[1] - c[2]) / SQ2
    v = (c[1] + c[2]) / SQ2
    print("[map] h=(slot1-slot2)/√2=%.4f  v=(slot1+slot2)/√2=%.4f  slot4=%.4f  slot7=%.4f"
          % (h, v, c[4], c[7]))
    act.close()


if __name__ == "__main__":
    main()
