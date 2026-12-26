#!/usr/bin/env python
"""pos_inobj.py —— 只在 KHPlayerActor 实例内部找角色坐标（不盲扫整堆）。

为什么换这条路（2026-11-04，第四次）
------------------------------------
前三版都是「全进程盲扫 float32 三元组」，失败原因不在算法而在候选空间：
2.3 GB 里有几十万个统计上像坐标的东西。刚才那轮的前 10 名长这样：

    (5.505, 4.076, 4.076) → (1.323, 1.036, 1.036)
    (2.0, -2.0, -2.0)     → (2.0,  2.0,  2.0)

**y 与 z 完全相等** —— 那是方向向量 / 矩阵元素，不是位置。而我的
「高度不变」判据 |dy-dz| < 0.30 在 y==z 时恒为 0，完美放行。

而 `nrtclass` 能直接给出 **261 个 KHPlayerActor 实例地址**（每局都成立，
只有 klass* 数值变）。261 × 0x800 = 512 KB —— 候选天然全是「角色对象」，
一趟十几秒，比盲扫快 500 倍。

判据
----
· A/B 两帧都在盒内，且 |y|>0.05 & |z|>0.05（挡掉标量/计数器）
· **|y - z| > 0.05** —— 反过来！角色坐标的 y 与 z 是不同轴（站立时
  y≈-2.45、z≈-2.50），方向向量与矩阵元素总是 y==z
· 水平距离 sqrt(dx² + ((dy+dz)/√2)²) ∈ [0.4, 6.0]
· 高度不变 |dy - dz| < 0.30
复核：同向连走 N 次，水平位移同号且量级一致，且每次读回来仍在盒内
（地址被覆盖成指针会读出 -7.6e35）。

用法
----
    py pos_inobj.py                  # 探方向 + 扫实例
    py pos_inobj.py --dir 5
    py pos_inobj.py --span 2048 --steps 3
"""
import argparse
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R

SQ2 = math.sqrt(2.0)
BOX_X, BOX_Y, BOX_Z = 16.0, 10.0, 10.0
H_LO, H_HI = 0.40, 6.00
MIN_FRAME = 8.0
CLASS = "KHPlayerActor"


def instances(limit=400):
    p = R.pid()
    r = R.su("/data/local/tmp/nrtclass --pid %s --class %s --top 1 --limit %d"
             % (p, CLASS, limit))
    out = []
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("obj=0x"):
            try:
                out.append(int(line[4:], 16))
            except ValueError:
                pass
    return sorted(set(out))


def read_win(rd, addr, span):
    try:
        b = rd.block_bin(addr, span)
    except Exception:
        return None
    if not b or len(b) < span:
        return None
    return np.frombuffer(b, dtype="<f4").copy()


def hdist(pa, pb):
    dx = pb[0] - pa[0]
    dh = ((pb[1] - pa[1]) + (pb[2] - pa[2])) / SQ2
    return math.sqrt(dx * dx + dh * dh)


def in_box(p):
    return all(math.isfinite(v) and abs(v) < lim for v, lim in
               zip(p, (BOX_X, BOX_Y, BOX_Z)))


def fdiff(a, b):
    return float(np.abs(a.astype("f4") - b.astype("f4")).mean())


def mdir(act, idx, hold):
    import nrt_stick
    nrt_stick.move_dir(act, idx, hold=hold, settle=0.28)
    time.sleep(0.18)


def probe_dirs(act):
    import shot
    p0 = shot.full()
    time.sleep(0.7)
    p1 = shot.full()
    print("[dir] 静置基线 %.3f" % fdiff(p0, p1))
    out = {}
    for d in (0, 1, 2, 3, 4, 5, 6, 7):
        before = shot.full()
        mdir(act, d, 0.45)
        after = shot.full()
        out[d] = fdiff(before, after)
        print("      dir %d -> %.3f %s" % (d, out[d], "★" if out[d] > MIN_FRAME else ""))
    return out


def win_cands(A, B, base, cap=2000):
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
        ok &= (np.abs(ay) > 0.05) & (np.abs(az) > 0.05)
        ok &= (np.abs(by) > 0.05) & (np.abs(bz) > 0.05)
        # ★ 角色坐标 y≠z；方向向量/矩阵元素 y==z
        ok &= np.abs(ay - az) > 0.05
        ok &= np.abs(by - bz) > 0.05
        dx = bx - ax
        dy = by - ay
        dz = bz - az
        dh = (dy + dz) / SQ2
        h = np.sqrt(dx * dx + dh * dh)
        ok &= (h > H_LO) & (h < H_HI)
        ok &= np.abs(dy - dz) < 0.30
    idx = np.nonzero(ok)[0]
    out = []
    for i in idx[:cap]:
        i = int(i)
        pa = (float(A[i]), float(A[i + 1]), float(A[i + 2]))
        pb = (float(B[i]), float(B[i + 1]), float(B[i + 2]))
        out.append((base + i * 4, pa, pb, hdist(pa, pb)))
    return out


def find(direction=None, span=2048, steps=3):
    rd = nrtread.open_reader()
    import nrtnet
    import nrt_stick
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)

    insts = instances()
    print("[inobj] %d 个 %s 实例" % (len(insts), CLASS))
    if not insts:
        print("[inobj] 拿不到实例（类名可能变了）")
        return 0
    t = time.time()
    W, bad = {}, 0
    for a in insts:
        w = read_win(rd, a, span)
        if w is None:
            bad += 1
            continue
        W[a] = w
    print("[inobj] 窗口读取 %.1fs（%d 个失败，共 %.0f KB）"
          % (time.time() - t, bad, len(W) * span / 1024.0))

    if direction is None:
        fd = probe_dirs(act)
        good = [d for d, v in fd.items() if v > MIN_FRAME]
        if not good:
            print("[inobj] 八方向全不动")
            return 0
        direction = max(good, key=lambda d: fd[d])
    print("[inobj] 采用方向 %d" % direction)

    mdir(act, direction, 0.90)
    cand = []
    t = time.time()
    for a, wa in W.items():
        wb = read_win(rd, a, span)
        if wb is None:
            continue
        cand += win_cands(wa, wb, a)
    print("[inobj] 差分 %.1fs，候选 %d" % (time.time() - t, len(cand)))

    cand.sort(key=lambda x: -x[3])
    for addr, pa, pb, h in cand[:12]:
        print("    0x%012x %s → %s  h=%.3f"
              % (addr, tuple(round(v, 3) for v in pa),
                 tuple(round(v, 3) for v in pb), h))

    print("[inobj] 复核（同向连走 %d 次）…" % steps)
    hit = []
    for addr, pa, pb, h1 in cand[:60]:
        chain = [pa, pb]
        okc = True
        for _ in range(steps - 1):
            mdir(act, direction, 0.90)
            v = rd.read_f32([addr, addr + 4, addr + 8])
            pc = (float(v[0]), float(v[1]), float(v[2]))
            if not in_box(pc):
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
        bad_one = False
        for v in vecs[1:]:
            if base[0] * v[0] + base[1] * v[1] <= 0:
                bad_one = True
                break
            if abs(v[2] - base[2]) > 1.2:
                bad_one = True
                break
        if bad_one:
            continue
        hit.append((addr, chain, vecs))
        print("  ★ 0x%012x %s  步长 %s"
              % (addr, " -> ".join("(%s)" % ",".join("%.2f" % x for x in p)
                                   for p in chain),
                 " ".join("%.2f" % v[2] for v in vecs)))
        if len(hit) >= 8:
            break

    if not hit:
        print("[inobj] 复核全灭")
        return 0
    hit.sort(key=lambda x: -x[2][0][2])
    addr, chain, vecs = hit[0]
    print("[inobj] 选定 0x%x = %s  步长 %s"
          % (addr, tuple(round(v, 3) for v in chain[-1]),
             " ".join("%.2f" % v[2] for v in vecs)))
    return addr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=int, default=None)
    ap.add_argument("--span", type=int, default=2048)
    ap.add_argument("--steps", type=int, default=3)
    a = ap.parse_args()
    addr = find(a.dir, a.span, a.steps)
    if addr:
        print("RESULT self 0x%x" % addr)
    return 0 if addr else 1


if __name__ == "__main__":
    sys.exit(main())
