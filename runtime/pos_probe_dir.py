#!/usr/bin/env python
"""pos_probe_dir.py —— 用一个「已知有效的方向」做整段差分找坐标。

为什么要这一步（2026-11-04）
----------------------------
`pos_near_hp.py` 用 dir=2（D/E，+x）做差分，结果「差分候选 0 个」。
根因不是算法：角色当时就贴在 +x 墙边，按 D 帧差只有 1.377（静置基线 1.526），
即**根本没动**。整段差分对这种「零位移」毫无办法。

这个脚本的做法
--------------
1. 四方向各按 0.35 s，用全屏帧差挑出**真正能驱动画面**的方向（阈值 > 8.0）
2. 在该方向上做「快照 A → 走 0.90 s → 快照 B」的整段差分
3. 三元组判据 + 分族去重 + 同向复核（再走一次，Δx 同号同量级）

用法
----
    py pos_probe_dir.py                 # 自动挑方向，找我方
    py pos_probe_dir.py --dir 6         # 指定方向（0=N 2=E 4=S 6=W）
    py pos_probe_dir.py --side opp --dir 6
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
BOX_X, BOX_Y, BOX_Z = 16.0, 10.0, 10.0
D_LO, D_HI = 0.4, 6.0
MIN_FRAME = 8.0


def anchor(side="self"):
    with open(os.path.join(MODELS, "hp_side.json"), encoding="utf-8") as f:
        return int(json.load(f)[side])


def seg_of(addr):
    pid = int(R.pid())
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        try:
            a, b = p[0].split("-")
            lo, hi = int(a, 16), int(b, 16)
        except ValueError:
            continue
        if lo <= addr < hi:
            return lo, hi
    return None


def rw_segs(min_mb=1.0):
    """当前进程所有匿名 rw 段（>=min_mb），按地址升序。"""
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


def all_rw_span():
    segs = rw_segs()
    return (segs[0][0], segs[-1][1]) if segs else (0, 0)


def readseg(rd, lo, hi):
    """整段读成 float32；未映射块填 0（保留地址映射关系）。"""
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
    if bad:
        print("        (%d/%d 块不可读)" % (bad, len(parts)))
    return np.frombuffer(b"".join(parts), dtype="<f4").copy()


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return (float(v[0]), float(v[1]), float(v[2]))


def fdiff(a, b):
    return float(np.abs(a.astype("f4") - b.astype("f4")).mean())


def mdir(act, idx, hold):
    import nrt_stick
    nrt_stick.move_dir(act, idx, hold=hold, settle=0.30)
    time.sleep(0.20)


def probe_dirs(act, cands=(0, 2, 4, 6, 1, 3, 5, 7)):
    """返回 {dir: frame_diff}，用全屏帧差判断哪个方向真的动。"""
    p0 = shot.full()
    time.sleep(0.7)
    p1 = shot.full()
    base = fdiff(p0, p1)
    print("[dir] 静置基线 %.3f" % base)
    out = {}
    for d in cands:
        before = shot.full()
        mdir(act, d, 0.45)
        after = shot.full()
        v = fdiff(before, after)
        out[d] = v
        print("      dir %d -> %.3f %s" % (d, v, "★" if v > MIN_FRAME else ""))
    return out


def diff_cand(A, B, lo):
    n = min(A.size, B.size)
    A, B = A[:n], B[:n]
    ax, ay, az = A[:-2], A[1:-1], A[2:]
    bx, by, bz = B[:-2], B[1:-1], B[2:]
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
        ok = np.isfinite(ax) & np.isfinite(ay) & np.isfinite(az)
        ok &= np.isfinite(bx) & np.isfinite(by) & np.isfinite(bz)
        for v in (ax, ay, az, bx, by, bz):
            ok &= np.abs(v) < BOX_Y
        ok &= np.abs(ax) < BOX_X
        ok &= np.abs(bx) < BOX_X
        ok &= np.abs(az) < BOX_Z
        ok &= np.abs(bz) < BOX_Z
        # 排除 y=z=0 的标量/计数器（上一版在这全灭）
        ok &= (np.abs(ay) > 0.05) & (np.abs(az) > 0.05)
        ok &= (np.abs(by) > 0.05) & (np.abs(bz) > 0.05)
        dx = bx - ax
        dy = by - ay
        dz = bz - az
        ok &= (np.abs(dx) > D_LO) & (np.abs(dx) < D_HI)
        ok &= np.abs(dy) < 0.30
        ok &= np.abs(dz) < 0.30
    idx = np.nonzero(ok)[0]
    out, seen = [], set()
    for i in idx:
        i = int(i)
        key = (round(float(B[i]), 3), round(float(B[i + 1]), 3),
               round(float(B[i + 2]), 3))
        if key in seen:
            continue
        seen.add(key)
        out.append((lo + i * 4,
                    (float(A[i]), float(A[i + 1]), float(A[i + 2])),
                    (float(B[i]), float(B[i + 1]), float(B[i + 2]))))
    return out


def in_box(p):
    return all(math.isfinite(v) and abs(v) < lim for v, lim in
               zip(p, (BOX_X, BOX_Y, BOX_Z)))


def find(side="self", direction=None):
    rd = nrtread.open_reader()
    import nrtnet
    import nrt_stick
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)

    if direction is None:
        fd = probe_dirs(act)
        good = [d for d, v in fd.items() if v > MIN_FRAME]
        if not good:
            print("[dir] 四方向全都不动 —— 角色被卡住或游戏不在战斗中")
            return 0
        direction = max(good, key=lambda d: fd[d])
    print("[dir] 采用方向 %d" % direction)

    lo, hi = all_rw_span()
    print("[near] 全进程 rw 跨度 0x%x-0x%x (%.0f MB)"
          % (lo, hi, (hi - lo) / 1048576))

    t0 = time.time()
    A = readseg(rd, lo, hi)
    mdir(act, direction, 0.90)
    B = readseg(rd, lo, hi)
    print("[near] 两趟快照 %.1fs" % (time.time() - t0))

    cand = diff_cand(A, B, lo)
    print("[near] 差分候选 %d" % len(cand))
    for addr, pa, pb in cand[:15]:
        ax = pb[0] - pa[0]
        print("    0x%012x %s → %s  Δx=%+.3f"
              % (addr, tuple(round(v, 3) for v in pa),
                 tuple(round(v, 3) for v in pb), ax))
    if not cand:
        return 0

    print("[near] 复核（同向再走 0.90 s）…")
    hit = []
    for addr, pa, pb in cand[:200]:
        mdir(act, direction, 0.90)
        pc = r3(rd, addr)
        if not in_box(pc):
            continue
        d1, d2 = pb[0] - pa[0], pc[0] - pb[0]
        if d1 * d2 <= 0 or abs(abs(d2) - abs(d1)) > 1.0:
            continue
        if abs(pa[1] - pc[1]) > 0.35 or abs(pa[2] - pc[2]) > 0.35:
            continue
        hit.append((addr, pc, d1, d2))
        print("  ★ 0x%012x %s → %s → %s  Δ=(%+.2f,%+.2f)"
              % (addr, tuple(round(v, 3) for v in pa),
                 tuple(round(v, 3) for v in pb),
                 tuple(round(v, 3) for v in pc), d1, d2))
        if len(hit) >= 8:
            break

    if not hit:
        print("[near] 复核全灭")
        return 0
    hit.sort(key=lambda t: -abs(t[2]))
    addr, pos, d1, d2 = hit[0]
    print("[near] 选定 0x%x = %s  Δ=%+.2f/%+.2f"
          % (addr, tuple(round(v, 3) for v in pos), d1, d2))
    return addr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", default="self", choices=("self", "opp"))
    ap.add_argument("--dir", type=int, default=None)
    a = ap.parse_args()
    addr = find(a.side, a.dir)
    if addr:
        print("RESULT %s 0x%x" % (a.side, addr))
    return 0 if addr else 1


if __name__ == "__main__":
    sys.exit(main())
