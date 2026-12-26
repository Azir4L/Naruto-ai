#!/usr/bin/env python
"""pos_near_hp.py —— 以「血量表」为锚点，在它所在堆段里找角色坐标。

为什么换路线（2026-11-04）
--------------------------
撞墙法扫「最大的匿名 rw 段」（192 MB），772 个候选在快照后重读全是 (0,0,0)，
说明角色对象不在那个段里。而血量表（HealthBar 组件）**每局都能从指纹精确定位**，
实测它落在 50 MB / 121 MB 的堆段中：

    self HealthBar 0x736d32719160  → 段 0x736d30f9e000-0x736d3419e000 ( 50 MB)
    opp  HealthBar 0x736d1b551160  → 段 0x736d141c4000-0x736d1bac4000 (121 MB)

角色本体与它的 HealthBar 同属一张对象图，必然在同一个 GC 堆段。

算法（整段差分，不逐点试探）
----------------------------
    快照 A（整段）→ 走 D 0.9 s → 快照 B（整段）
    三元组判据：A/B 都有限且在盒内、A/B 都不全零、
               |Δx| ∈ (0.5, 4.5)（0.9 s ≈ 1.4~1.8 身位）、|Δy|<0.25、|Δz|<0.25
    → 分族去重 → 逐候选复核：再走 D，Δx 同号且量级一致

**上一版的教训（勿重犯）**：
  1. 结构过滤不能只看 |y-z|<0.35 —— y=0,z=0 恒成立，会把计数器全放进来；
     必须要求 |y|>0.05 且 |z|>0.05。
  2. 走完必须重新校验 B 的数值仍在盒内 —— 否则地址被覆盖成指针时，
     Δx 会是 -7.6e35 这种天文数字，却"通过"了 |Δx|>0.6 的判据。

用法
----
    py pos_near_hp.py                  # 找我方（锚点 = hp_side.json 的 self）
    py pos_near_hp.py --side opp       # 找敌方
    py pos_near_hp.py --span 24        # 只扫锚点 ±24 MB（默认整段）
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

MODELS = os.path.join(HERE, "..", "models")
MAXB = 256 * 1024
SQ2 = math.sqrt(2.0)
BOX_X = 16.0
BOX_Y = 10.0
BOX_Z = 10.0
DX_LO, DX_HI = 0.5, 4.5


def grd(a, b):
    dx = a[0] - b[0]
    dh = ((a[1] - b[1]) + (a[2] - b[2])) / SQ2
    return math.sqrt(dx * dx + dh * dh)


def anchor(side="self"):
    with open(os.path.join(MODELS, "hp_side.json"), encoding="utf-8") as f:
        d = json.load(f)
    return int(d[side])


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
    if bad:
        print("        (%d/%d 块不可读，用 0 填)" % (bad, len(parts)))
    return np.frombuffer(b"".join(parts), dtype="<f4").copy()


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return (float(v[0]), float(v[1]), float(v[2]))


def in_box(p):
    return (math.isfinite(p[0]) and math.isfinite(p[1]) and math.isfinite(p[2])
            and abs(p[0]) < BOX_X and abs(p[1]) < BOX_Y and abs(p[2]) < BOX_Z)


def nonzero(p):
    return not (p[0] == 0.0 and p[1] == 0.0 and p[2] == 0.0)


def move(act, idx, hold):
    import nrt_stick
    nrt_stick.move_dir(act, idx, hold=hold, settle=0.35)
    time.sleep(0.25)


def diff_candidates(A, B, lo):
    """整段差分，返回 [(addr, pA, pB)]。"""
    n = min(A.size, B.size)
    A, B = A[:n], B[:n]
    ax, ay, az = A[:-2], A[1:-1], A[2:]
    bx, by, bz = B[:-2], B[1:-1], B[2:]
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
        ok = np.isfinite(ax) & np.isfinite(ay) & np.isfinite(az)
        ok &= np.isfinite(bx) & np.isfinite(by) & np.isfinite(bz)
        ok &= (np.abs(ax) < BOX_X) & (np.abs(ay) < BOX_Y) & (np.abs(az) < BOX_Z)
        ok &= (np.abs(bx) < BOX_X) & (np.abs(by) < BOX_Y) & (np.abs(bz) < BOX_Z)
        # **必须排除 y=z=0 的计数器**（上一版就是在这里全灭）
        ok &= (np.abs(ay) > 0.05) & (np.abs(az) > 0.05)
        ok &= (np.abs(by) > 0.05) & (np.abs(bz) > 0.05)
        dx = bx - ax
        ok &= (np.abs(dx) > DX_LO) & (np.abs(dx) < DX_HI)
        ok &= np.abs(by - ay) < 0.25
        ok &= np.abs(bz - az) < 0.25
    idx = np.nonzero(ok)[0]
    out = []
    seen = set()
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


def find(side="self", span_mb=0.0):
    rd = nrtread.open_reader()
    import nrtnet
    act = nrtnet.ActClient()
    import nrt_stick
    nrt_stick.ensure(act, force=True)

    anc = anchor(side)
    seg = seg_of(anc)
    if not seg:
        print("[near] 锚点 0x%x 不在任何 rw 段" % anc)
        return 0
    lo, hi = seg
    if span_mb:
        lo = max(lo, anc - int(span_mb * 1048576))
        hi = min(hi, anc + int(span_mb * 1048576))
    print("[near] 锚点 0x%x 段 0x%x-0x%x，扫 %.0f MB"
          % (anc, seg[0], seg[1], (hi - lo) / 1048576))

    t0 = time.time()
    A = readseg(rd, lo, hi)
    move(act, 2, 0.90)              # 走 D（+x）
    B = readseg(rd, lo, hi)
    print("[near] 两趟整段快照 %.1fs" % (time.time() - t0))

    cand = diff_candidates(A, B, lo)
    print("[near] 差分候选 %d 个" % len(cand))
    for addr, pa, pb in cand[:15]:
        print("    0x%012x %s → %s  Δx=%+.3f"
              % (addr, tuple(round(v, 3) for v in pa),
                 tuple(round(v, 3) for v in pb), pb[0] - pa[0]))
    if not cand:
        return 0

    # 复核：再走一次 D，Δx 必须同号、量级一致，且值仍在盒内
    print("[near] 复核（再走 D 0.9 s）…")
    hit = []
    for addr, pa, pb in cand[:200]:
        move(act, 2, 0.90)
        pc = r3(rd, addr)
        if not in_box(pc) or not nonzero(pc):
            continue
        d1 = pb[0] - pa[0]
        d2 = pc[0] - pb[0]
        if d1 * d2 > 0 and abs(d2 - d1) < 0.8 and abs(pa[1] - pc[1]) < 0.3:
            hit.append((addr, pc, (d1, d2)))
            print("  ★ 0x%012x %s → %s → %s  Δ=(%+.2f,%+.2f)"
                  % (addr, tuple(round(v, 3) for v in pa),
                     tuple(round(v, 3) for v in pb),
                     tuple(round(v, 3) for v in pc), d1, d2))
            if len(hit) >= 8:
                break

    if not hit:
        print("[near] 复核全灭")
        return 0
    hit.sort(key=lambda t: -abs(t[2][0]))
    addr, pos, dd = hit[0]
    print("[near] 选定 0x%x = %s  Δx=%+.2f/%+.2f"
          % (addr, tuple(round(v, 3) for v in pos), dd[0], dd[1]))
    return addr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", default="self", choices=("self", "opp"))
    ap.add_argument("--span", type=float, default=0.0)
    a = ap.parse_args()
    addr = find(a.side, a.span)
    if addr:
        print("RESULT %s 0x%x" % (a.side, addr))
    return 0 if addr else 1


if __name__ == "__main__":
    sys.exit(main())
