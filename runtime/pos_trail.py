#!/usr/bin/env python
"""pos_trail.py —— 在 nrtunity 命中的窗口里就地找「位置轨迹数组」。

线索（2026-11-03 22:40）：
    nrtunity --diff 在移动后只报 1 个候选 0x73a1898a35c4，
    其 ±0x400 窗口里是一条 x 递增的三元组序列：
        7.109, -0.114, 0.000
        7.619, -0.140, 0.000
        7.800, -0.147, 0.000
        7.987, -0.158, 0.000
    而命中点本身是 [1, 1, 0, 7.744, -2.727, 2.073, ...] —— y=-2.727 正好落在角色地面带。

结论方向：这不是「单个 Transform」，而是**每帧写一条的三元组数组**（轨迹/历史）。
数组末尾那条就是当前位置。所以只要：
    ① 在这一小片窗口里枚举所有 float 三元组；
    ② 用 y ∈ GROUND 带筛掉特效/粒子；
    ③ 移动后看哪一组的最后一个元素跟着变 —— 就拿到坐标。

优点：只读 < 1 MB，绝不触发 libhoudini 崩溃，也不受板边影响。

用法：
    py pos_trail.py --find              # 在当前 nrtunity 命中点附近找候选
    py pos_trail.py --find --center 0x73a1898a35c4
    py pos_trail.py --watch 8           # 打印候选 8 次（每 0.3 s 一次）
"""
import os
import sys
import time
import struct
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

GROUND = (-3.4, -1.9)          # 角色脚下 y
BOX_X = (-10.0, 10.0)
BOX_Z = (-8.0, 8.0)
WIN = 0x20000                  # 128 KB 窗口


def reader(pid=None):
    import nrt_state as S
    pid = pid or S._pid_int()
    rd = S.reader()
    if rd:
        rd.set_pid(pid)
    return rd, pid


def triples_at(buf, base):
    """从 buf 里枚举所有 4 字节对齐的 (x,y,z)，返回 [(addr, x, y, z)]。"""
    f = np.frombuffer(buf, dtype=np.float32)
    if len(f) < 3:
        return []
    a, b, c = f[:-2], f[1:-1], f[2:]
    ok = (np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
          & (b >= GROUND[0]) & (b <= GROUND[1])
          & (a >= BOX_X[0]) & (a <= BOX_X[1])
          & (c >= BOX_Z[0]) & (c <= BOX_Z[1])
          & (np.abs(a) > 1e-4))
    idx = np.nonzero(ok)[0]
    return [(base + int(i) * 4, float(a[i]), float(b[i]), float(c[i])) for i in idx]


def scan_win(rd, center, win=WIN):
    lo = max(0, center - win // 2)
    buf, bad = rd.read_block(lo, win)
    return triples_at(buf, lo)


def find(rd, center=None):
    if center is None:
        center = auto_center(rd)
        if not center:
            print("!! 没拿到 nrtunity 命中点，用 --center 指定")
            return []
    cand = scan_win(rd, center)
    print("[trail] 中心 0x%x，窗口内地面带三元组 %d 个" % (center, len(cand)))
    # 按「地址连续的成串」分组：相邻命中地址差 <= 64
    groups, cur = [], []
    for c in cand:
        if cur and c[0] - cur[-1][0] > 64:
            groups.append(cur)
            cur = []
        cur.append(c)
    if cur:
        groups.append(cur)
    groups.sort(key=len, reverse=True)
    print("[trail] 成串分组 %d 个，最长 %d 条" % (len(groups), len(groups[0]) if groups else 0))
    for g in groups[:6]:
        print("  组 @0x%x  共 %d 条  首 %s  末 %s"
              % (g[0][0], len(g),
                 "(%.2f,%.2f,%.2f)" % g[0][1:],
                 "(%.2f,%.2f,%.2f)" % g[-1][1:]))
    return groups


def auto_center(rd):
    """跑一次 nrtunity --diff，拿它报的第一个地址当中心。"""
    import pos_unity as PU
    from nrtnet import ActClient
    import nrt_state as S
    pid = S._pid_int()
    act = ActClient()

    def during():
        act.send("act1 2")
        time.sleep(0.85)
        act.send("act1 8")
        time.sleep(0.3)

    try:
        r = PU.run_diff(pid, during, gap_ms=2600, min_d=0.02, max_d=400)
    except SystemExit as e:
        print("!! nrtunity 失败:", e)
        return 0
    mv = r.get("moved", [])
    print("[trail] nrtunity 命中 %d 个" % len(mv))
    for m in mv[:6]:
        print("   ", m["addr"], [round(x, 2) for x in m["a"]],
              "->", [round(x, 2) for x in m["b"]])
    if not mv:
        return 0
    return int(str(mv[0]["addr"]), 16)


def watch(rd, groups, n=8, gap=0.3):
    """对每组取最后一条，打印 n 次，看谁在动。"""
    tails = [(g[-1][0], g) for g in groups[:6]]
    print("[trail] 监视 %d 组" % len(tails))
    for k in range(n):
        row = []
        for addr, g in tails:
            try:
                buf, _ = rd.read_block(addr, 12)
                x, y, z = struct.unpack("<3f", buf)
                row.append("%8.2f" % x)
            except Exception:
                row.append("   err ")
        print("  t%d  x: %s" % (k, " ".join(row)))
        time.sleep(gap)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--center", type=lambda x: int(x, 0), default=0)
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--watch", type=int, default=0)
    a = ap.parse_args()

    rd, pid = reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    print("[trail] pid=%d" % pid)
    center = a.center or auto_center(rd)
    if not center:
        return
    groups = find(rd, center)
    if groups and a.watch:
        watch(rd, groups, a.watch)


if __name__ == "__main__":
    main()
