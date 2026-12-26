#!/usr/bin/env python
"""pos_scan.py —— 全进程逐段差分找角色坐标（撞墙法的替代）。

为什么推倒重来（2026-11-04）
----------------------------
`pos_rebuild.find_self()` 的撞墙法有 772 个候选，起点基本都是 (0,0,0)、(16,0,0)，
Δx 恰好 15.30 —— 这**不是角色坐标**，是「累计位移缓冲区」（和早前查到的
`5245→5246` 一路 +1.23 同一族）。角色本体不在被扫的那个 192 MB 段里。

所以改成：
    1. 先探四方向，挑出**真正能驱动画面**的（贴墙时按 D 帧差只有 1.0，等于没动）
    2. 对进程内每个 rw 段（>=1 MB）各做一次「快照 A → 走 → 快照 B」差分
    3. 同一段内做三元组判据，跨段汇总后复核

判据（每条都吃过亏）
--------------------
· A/B 三分量都有限、都在盒内（|x|<16 |y|<10 |z|<10）
· **|ay|>0.05 且 |az|>0.05** —— 否则 y=z=0 的标量/计数器全进来（上一版 0 候选的另一面）
· 位移只在水平面：主位移分量 > 0.4、另两个分量 < 0.30
· 复核：同方向再走一次，位移同号且量级差 < 1.0，且**读回来仍在盒内**
  （地址若被覆盖成指针会读成 -7.6e35，必须靠盒子判据挡掉）

用法
----
    py pos_scan.py                  # 探方向 + 全进程扫我方
    py pos_scan.py --dir 5          # 指定方向
    py pos_scan.py --min-mb 8       # 只扫 >=8 MB 的段（快一半）
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R
import shot

MODELS = os.path.join(HERE, "..", "models")
MAXB = 256 * 1024
SQ2 = math.sqrt(2.0)
BOX_X, BOX_Y, BOX_Z = 16.0, 10.0, 10.0
H_LO, H_HI = 0.40, 6.00
MIN_FRAME = 8.0


def hdist(pa, pb):
    """地面（水平面）距离：x 与 (dy+dz)/√2 合成的长度。"""
    dx = pb[0] - pa[0]
    dh = ((pb[1] - pa[1]) + (pb[2] - pa[2])) / SQ2
    return math.sqrt(dx * dx + dh * dh)


def rw_segs(min_mb=1.0):
    pid = int(R.pid())
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        try:
            a, b = p[0].split("-")
            lo, hi = int(a, 16), int(b, 16)
        except ValueError:
            continue
        if (hi - lo) / 1048576.0 < min_mb:
            continue
        rows.append((lo, hi))
    rows.sort()
    return rows


def readseg(rd, lo, hi):
    parts, bad = [], 0
    a = lo
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            parts.append(rd.block_bin(a, n))
        except Exception:
            parts.append(bytes(n))
            bad += 1
        a += n
    return np.frombuffer(b"".join(parts), dtype="<f4").copy(), bad


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return (float(v[0]), float(v[1]), float(v[2]))


def in_box(p):
    return all(math.isfinite(v) and abs(v) < lim for v, lim in
               zip(p, (BOX_X, BOX_Y, BOX_Z)))


def nonzero(p):
    return not (p[0] == 0.0 and p[1] == 0.0 and p[2] == 0.0)


def fdiff(a, b):
    return float(np.abs(a.astype("f4") - b.astype("f4")).mean())


def mdir(act, idx, hold):
    import nrt_stick
    nrt_stick.move_dir(act, idx, hold=hold, settle=0.30)
    time.sleep(0.20)


def probe_dirs(act, cands=(0, 2, 4, 6, 1, 3, 5, 7)):
    p0 = shot.full()
    time.sleep(0.7)
    p1 = shot.full()
    print("[dir] 静置基线 %.3f" % fdiff(p0, p1))
    out = {}
    for d in cands:
        before = shot.full()
        mdir(act, d, 0.45)
        after = shot.full()
        out[d] = fdiff(before, after)
        print("      dir %d -> %.3f %s" % (d, out[d], "★" if out[d] > MIN_FRAME else ""))
    return out


def seg_cands(A, B, lo):
    """单段内差分。返回 [(addr, pA, pB, 主轴)]。"""
    n = min(A.size, B.size)
    if n < 8:
        return []
    A, B = A[:n], B[:n]
    ax, ay, az = A[:-2], A[1:-1], A[2:]
    bx, by, bz = B[:-2], B[1:-1], B[2:]
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
        ok = np.isfinite(ax) & np.isfinite(ay) & np.isfinite(az)
        ok &= np.isfinite(bx) & np.isfinite(by) & np.isfinite(bz)
        ok &= (np.abs(ax) < BOX_X) & (np.abs(ay) < BOX_Y) & (np.abs(az) < BOX_Z)
        ok &= (np.abs(bx) < BOX_X) & (np.abs(by) < BOX_Y) & (np.abs(bz) < BOX_Z)
        # y=z=0 的标量/计数器一律挡掉（上一版 0 候选的另一面）
        ok &= (np.abs(ay) > 0.05) & (np.abs(az) > 0.05)
        ok &= (np.abs(by) > 0.05) & (np.abs(bz) > 0.05)
        dx = bx - ax
        dy = by - ay
        dz = bz - az
        # 水平面投影：水平轴 (0,1,1)/√2，高度轴 (0,1,-1)/√2
        dh = (dy + dz) / SQ2
        h = np.sqrt(dx * dx + dh * dh)
        ok &= (h > H_LO) & (h < H_HI)
        # 高度必须不变
        ok &= np.abs(dy - dz) < 0.30
    idx = np.nonzero(ok)[0]
    out = []
    for i in idx[:4000]:
        i = int(i)
        pa = (float(A[i]), float(A[i + 1]), float(A[i + 2]))
        pb = (float(B[i]), float(B[i + 1]), float(B[i + 2]))
        out.append((lo + i * 4, pa, pb, hdist(pa, pb)))
    return out


def find(side="self", direction=None, min_mb=1.0, steps=3):
    rd = nrtread.open_reader()
    import nrtnet
    import nrt_stick
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)

    if direction is None:
        fd = probe_dirs(act)
        good = [d for d, v in fd.items() if v > MIN_FRAME]
        if not good:
            print("[dir] 四方向全不动 —— 角色被卡住")
            return 0
        direction = max(good, key=lambda d: fd[d])
    print("[dir] 采用方向 %d" % direction)

    segs = rw_segs(min_mb)
    tot = sum(h - l for l, h in segs) / 1048576.0
    print("[scan] %d 段 / %.0f MB（>=%.0f MB）" % (len(segs), tot, min_mb))

    t0 = time.time()
    A, B, bad = {}, {}, 0
    for lo, hi in segs:
        a, bd = readseg(rd, lo, hi)
        A[lo] = a
        bad += bd
    print("[scan] 快照 A 完成 %.1fs (不可读块 %d)" % (time.time() - t0, bad))
    mdir(act, direction, 0.90)
    t1 = time.time()
    for lo, hi in segs:
        b, bd = readseg(rd, lo, hi)
        B[lo] = b
        bad += bd
    print("[scan] 快照 B 完成 %.1fs (累计不可读 %d)" % (time.time() - t1, bad))

    cand = []
    for lo, hi in segs:
        cand += seg_cands(A[lo], B[lo], lo)
    del A, B
    print("[scan] 差分候选 %d" % len(cand))

    # 按位移量降序复核（真角色 0.9 s 走 1.4~4.3 身位）
    cand.sort(key=lambda t: -t[3])
    for addr, pa, pb, h in cand[:10]:
        print("    0x%012x %s → %s  h=%.3f"
              % (addr, tuple(round(v, 3) for v in pa),
                 tuple(round(v, 3) for v in pb), h))

    print("[scan] 复核（同向连走 %d 次）…" % steps)
    hit = []
    for addr, pa, pb, h1 in cand[:150]:
        chain = [pa, pb]
        okc = True
        for _ in range(steps - 1):
            mdir(act, direction, 0.90)
            pc = r3(rd, addr)
            if not in_box(pc) or not nonzero(pc):
                okc = False
                break
            chain.append(pc)
        if not okc:
            continue
        vecs = []
        for k in range(len(chain) - 1):
            dx = chain[k + 1][0] - chain[k][0]
            dh = ((chain[k + 1][1] - chain[k][1]) + (chain[k + 1][2] - chain[k][2])) / SQ2
            vecs.append((dx, dh, math.hypot(dx, dh)))
        if any(v[2] < H_LO for v in vecs):
            continue
        base = vecs[0]
        consistent = True
        for v in vecs[1:]:
            if base[0] * v[0] + base[1] * v[1] <= 0:
                consistent = False
                break
            if abs(v[2] - base[2]) > 1.2:
                consistent = False
                break
        if not consistent:
            continue
        hit.append((addr, chain, vecs))
        print("  ★ 0x%012x %s  步长 %s"
              % (addr, " -> ".join("(%s)" % ",".join("%.2f" % x for x in p)
                                   for p in chain),
                 " ".join("%.2f" % v[2] for v in vecs)))
        if len(hit) >= 8:
            break

    if not hit:
        print("[scan] 复核全灭")
        return 0
    hit.sort(key=lambda t: -t[2][0][2])
    addr, chain, vecs = hit[0]
    print("[scan] 选定 0x%x = %s" % (addr, tuple(round(v, 3) for v in pos)))
    return addr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", default="self", choices=("self", "opp"))
    ap.add_argument("--dir", type=int, default=None)
    ap.add_argument("--min-mb", type=float, default=1.0)
    ap.add_argument("--steps", type=int, default=3)
    a = ap.parse_args()
    addr = find(a.side, a.dir, a.min_mb, a.steps)
    if addr:
        print("RESULT %s 0x%x" % (a.side, addr))
    return 0 if addr else 1


if __name__ == "__main__":
    sys.exit(main())
