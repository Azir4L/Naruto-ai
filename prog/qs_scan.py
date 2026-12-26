# -*- coding: utf-8 -*-
"""纯 dd 通道扫 Q32.32 stride16 坐标三元组，落盘成快照，供两次快照差分定位活体坐标。

布局（项目已确认，见 runtime/transform.py）：
    addr+0x00 = x (int64 / 2^32)   addr+0x08 = flag (int64 == 1)
    addr+0x10 = y                  addr+0x18 = flag
    addr+0x20 = z                  addr+0x28 = flag

用法:
    cd runtime
    py -u ../prog/qs_scan.py <pid> <out.json> [budget_mb] [--ax 14] [--ay 8] [--az 14]
"""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import klass_rebase as KR  # noqa: E402
import mem_dd as MD  # noqa: E402

CH = 8 * 1048576
SC = float(1 << 32)


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return float(sys.argv[i + 1])
    return d


def scan_buf(base, buf, ax, ay, az):
    n = len(buf) // 8
    if n < 8:
        return []
    a = np.frombuffer(buf[:n * 8], dtype="<i8")
    is1 = (a == 1)
    if not is1.any():
        return []
    # 需要 i、i+2、i+4 三个位置都是 flag==1，且 i>=1
    ok = is1[:-4] & is1[2:-2] & is1[4:]
    idx = np.where(ok)[0]
    if not len(idx):
        return []
    idx = idx[idx >= 1]
    idx = idx[idx + 5 < n]
    if not len(idx):
        return []
    x = a[idx - 1] / SC
    y = a[idx + 1] / SC
    z = a[idx + 3] / SC
    m = ((np.abs(x) < ax) & (np.abs(y) < ay) & (np.abs(z) < az)
         & ~((np.abs(x) < 1e-6) & (np.abs(z) < 1e-6)))
    if not m.any():
        return []
    idx = idx[m]
    return [(base + int(i) * 8, float(x[k]), float(y[k]), float(z[k]))
            for k, i in enumerate(idx.tolist())]


def main():
    pid = int(sys.argv[1])
    out = sys.argv[2]
    budget = float(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else 2700.0
    ax, ay, az = arg("--ax", 14.0), arg("--ay", 8.0), arg("--az", 14.0)

    rows = KR.maps_rows(pid)
    segs = [(lo, hi) for lo, hi, perm, name in rows
            if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)]
    segs.sort()
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[plan] %d 段 / %.0f MB (budget %.0f)" % (len(segs), total, budget), flush=True)

    t0 = time.time()
    pts = []
    used = 0.0
    for si, (lo, hi) in enumerate(segs):
        if used > budget:
            print("[stop] 预算用尽 %.0f MB" % used, flush=True)
            break
        a = lo
        while a < hi:
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if b:
                pts.extend(scan_buf(a, b, ax, ay, az))
            a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] 进程消失 @seg %d 0x%x" % (si, lo), flush=True)
            break
        if si % 20 == 0:
            print("  seg %d/%d used %.0f MB hits %d  %.0fs"
                  % (si, len(segs), used, len(pts), time.time() - t0), flush=True)

    json.dump({"pid": pid, "t": time.time(), "used_mb": used,
               "pts": [[h, x, y, z] for h, x, y, z in pts]},
              open(out, "w", encoding="utf-8"))
    print("[done] %d 候选 / 扫了 %.0f MB / %.1fs -> %s"
          % (len(pts), used, time.time() - t0, out), flush=True)


if __name__ == "__main__":
    main()
