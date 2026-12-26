# -*- coding: utf-8 -*-
"""逐 Q32 值（16 字节对齐）全量快照 + 两快照差分：找真正跟随走位变化的字段。

与 qs_scan.py 的区别：不做「三元组」组合（Q32 数组是密集的，任意 3 个连续分量都会
被误判成三元组），而是把每个 16 字节槽的数值本体记录下来按地址比对。

用法:
    cd runtime
    py -u ../prog/q32_all.py <pid> <out.json> [budget_mb]
    py -u ../prog/q32_diff.py <A.json> <B.json> [min_d]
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
LO, HI = -40.0, 40.0


def scan_buf(base, buf):
    n = len(buf) // 8
    if n < 8:
        return []
    a = np.frombuffer(buf[:n * 8], dtype="<i8")
    flags = (a == 1)
    # 值槽 = flag 前一个 8 字节
    idx = np.where(flags)[0]
    idx = idx[idx >= 1]
    if not len(idx):
        return []
    v = a[idx - 1] / SC
    m = (v > LO) & (v < HI) & ~(np.abs(v) < 1e-7)
    idx = idx[m]
    vv = v[m]
    return [(base + int(i) * 8, float(vv[k])) for k, i in enumerate(idx.tolist())]


def main():
    pid = int(sys.argv[1])
    out = sys.argv[2]
    budget = float(sys.argv[3]) if len(sys.argv) > 3 else 2700.0
    rows = KR.maps_rows(pid)
    segs = [(lo, hi) for lo, hi, perm, name in rows
            if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)]
    segs.sort()
    print("[plan] %d 段 / %.0f MB" % (len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)
    t0 = time.time()
    out_rows = []
    used = 0.0
    for si, (lo, hi) in enumerate(segs):
        if used > budget:
            break
        a = lo
        while a < hi:
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if b:
                out_rows.extend(scan_buf(a, b))
            a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] @seg %d" % si, flush=True)
            break
    json.dump({"pid": pid, "t": time.time(), "used_mb": used, "vals": out_rows},
              open(out, "w", encoding="utf-8"))
    print("[done] %d 值 / %.0f MB / %.1fs" % (len(out_rows), used, time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
