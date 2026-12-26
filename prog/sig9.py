# -*- coding: utf-8 -*-
"""按「9 槽 Q32.32 坐标结构」的精确形态做全内存指纹扫描。

已确认的我方结构（0x7950c89f16e0）形态：
    idx:   0    1    2    3    4    5    6    7    8
    val:   A    B    B    A    0    B    A    0    B
其中 A = 东西轴（move 2/6 改变，slot 0/3/6 同步），B = 南北轴（slot 1/2/5/8 同步），
slot 4/7 恒为 0。flag（每槽 +8）必须全为 1。

用这个形态全内存匹配，能找出同一段代码创建的所有实例（我方 + 对手 + 可能的其它 actor）。

用法:
    cd runtime
    py -u ../prog/sig9.py <pid> <out.json> [budget_mb] [--absmax 40]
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


def afloat(name, d):
    if name in sys.argv:
        return float(sys.argv[sys.argv.index(name) + 1])
    return d


def scan_buf(base, buf, absmax):
    """返回 [(addr_of_slot0, A, B), ...]"""
    n = len(buf) // 8
    if n < 40:
        return []
    w = np.frombuffer(buf[:n * 8], dtype="<i8")
    vals = w[0::2]          # 偶数索引 = 值槽
    flags = w[1::2]         # 奇数索引 = flag 槽
    m = len(vals)
    if m < 9:
        return []
    K = m - 8
    ok = (flags[0:0 + K] == 1)
    for t in range(1, 9):
        ok &= (flags[t:t + K] == 1)
    if not ok.any():
        return []
    A = vals[0:0 + K]
    B = vals[1:1 + K]
    ok &= (A == vals[3:3 + K]) & (A == vals[6:6 + K])
    ok &= (B == vals[2:2 + K]) & (B == vals[5:5 + K]) & (B == vals[8:8 + K])
    ok &= (vals[4:4 + K] == 0) & (vals[7:7 + K] == 0)
    ok &= (A != B)
    if not ok.any():
        return []
    idx = np.nonzero(ok)[0]
    a_v = A[idx] / SC
    b_v = B[idx] / SC
    lim = float(absmax)
    good = (np.abs(a_v) < lim) & (np.abs(b_v) < lim)
    idx, a_v, b_v = idx[good], a_v[good], b_v[good]
    return [(base + int(i) * 16, float(x), float(y))
            for i, x, y in zip(idx.tolist(), a_v.tolist(), b_v.tolist())]


def main():
    pid = int(sys.argv[1])
    out = sys.argv[2]
    budget = float(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else 2700.0
    absmax = afloat("--absmax", 40.0)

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
                pts.extend(scan_buf(a, b, absmax))
                a += len(b) - (len(b) % 16)
            else:
                a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] 进程消失 @seg %d 0x%x" % (si, lo), flush=True)
            break
        if si % 20 == 0:
            print("  seg %d/%d used %.0f MB hits %d  %.0fs"
                  % (si, len(segs), used, len(pts), time.time() - t0), flush=True)

    json.dump({"pid": pid, "t": time.time(), "used_mb": used, "absmax": absmax,
               "pts": [[h, A, B] for h, A, B in pts]},
              open(out, "w", encoding="utf-8"))
    print("[done] %d 命中 / 扫了 %.0f MB / %.1fs -> %s"
          % (len(pts), used, time.time() - t0, out), flush=True)
    # 值分组：同时刻我方与对手若在同一点会成对出现
    groups = {}
    for h, A, B in pts:
        groups.setdefault((round(A, 3), round(B, 3)), []).append(h)
    print("[groups] 不同 (A,B) %d 个" % len(groups))
    for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:15]:
        print("  A=%8.3f B=%8.3f  n=%d  %s" % (k[0], k[1], len(v),
                                               " ".join("0x%x" % x for x in v[:8])))


if __name__ == "__main__":
    main()
