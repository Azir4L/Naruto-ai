# -*- coding: utf-8 -*-
"""纯 dd 通道扫描 Q32.32 stride16 坐标三元组。
布局（项目已确认）：addr+0x00 = x(int64/2^32), +0x08 = flag(1),
                     addr+0x10 = y, +0x18 = flag, addr+0x20 = z, +0x28 = flag
用法: py -u q32_scan.py <pid> [limit_mb] [--all]
输出候选地址与 (x,y,z)。
"""
import sys, os, struct
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

CH = 8 * 1048576
SC = float(1 << 32)


def segs(pid, min_mb=1.0, anon_only=True):
    rows = KR.maps_rows(pid)
    out = []
    for lo, hi, perm, name in rows:
        if not perm.startswith("rw"):
            continue
        if anon_only and name:
            continue
        if (hi - lo) < min_mb * 1048576:
            continue
        out.append((lo, hi))
    out.sort()
    return out


def scan_buf(base, buf):
    """返回 [(addr, x, y, z)]"""
    n = len(buf) // 8
    if n < 6:
        return []
    a = np.frombuffer(buf[: n * 8], dtype="<i8")
    m = (a == 1)
    if not m.any():
        return []
    idx = np.where(m)[0]
    # 需要 idx, idx+2, idx+4 都命中
    s = set(idx.tolist())
    out = []
    for i in idx.tolist():
        if (i + 2) in s and (i + 4) in s and (i - 1) >= 0:
            xi = int(a[i - 1]); yi = int(a[i + 1]); zi = int(a[i + 3])
            x = xi / SC; y = yi / SC; z = zi / SC
            if not (-14.0 < x < 14.0 and -14.0 < y < 14.0 and -14.0 < z < 14.0):
                continue
            if abs(x) < 1e-6 and abs(y) < 1e-6 and abs(z) < 1e-6:
                continue
            out.append((base + (i - 1) * 8, x, y, z))
    return out


def main():
    pid = int(sys.argv[1])
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 700.0
    all_seg = "--all" in sys.argv
    ss = segs(pid, 1.0, not all_seg)
    total = sum(hi - lo for lo, hi in ss) / 1048576.0
    print("[plan] %d 段 / %.0f MB (budget %.0f)" % (len(ss), total, budget))
    used = 0.0
    hits = []
    for lo, hi in ss:
        if used > budget:
            print("[stop] 预算用尽 %.0f MB" % used)
            break
        a = lo
        while a < hi:
            n = min(CH, hi - a)
            b = MD.read(pid, a, n)
            if b:
                hits.extend(scan_buf(a, b))
            a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] 进程消失 @0x%x" % lo)
            break
    print("[hits] %d 个候选 (扫了 %.0f MB)" % (len(hits), used))
    for addr, x, y, z in hits[:60]:
        print("  0x%x  (%.4f, %.4f, %.4f)" % (addr, x, y, z))


if __name__ == "__main__":
    main()
