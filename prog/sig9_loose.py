# -*- coding: utf-8 -*-
"""放宽判据的 9 槽 Q32.32 扫描（专为「观战/空中」场景）。

★ 为什么原来的 sig9 判据在观战下会漏
  sig9.py 要求 B 的三份镜像全等（slot1 == slot2 == slot5 == slot8）。
  但坐标结构里 (slot0, slot1, slot2) = (x, y, z)，且 **y = z + √2·h**。
  只要角色离地（跳跃、被击飞、倒地），y ≠ z → B 的三份就不再相等，
  整个候选被丢弃。观战回放里双方几乎一直在空中，所以 sig9 只命中 6 个。

★ 本脚本的判据（只保留与「是否离地」无关的部分）
  - flag（每槽 +8）全为 1
  - A 三份相等：slot0 == slot3 == slot6   （x 轴，水平移动才变）
  - slot4 == slot7 == 0                    （保留槽恒空）
  - 不检查 slot1/2/5/8 的关系
  - |A| < absmax

用法:
    cd runtime
    py -u ../prog/sig9_loose.py <pid> <out.json> [budget_mb] [--absmax 40]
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


def scan_buf(base, buf, absmax, maxhits=400):
    n = len(buf) // 8
    if n < 40:
        return []
    w = np.frombuffer(buf[:n * 8], dtype="<i8")
    vals = w[0::2]
    flags = w[1::2]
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
    ok &= (A == vals[3:3 + K]) & (A == vals[6:6 + K])
    ok &= (vals[4:4 + K] == 0) & (vals[7:7 + K] == 0)
    ok &= (A != 0)
    if not ok.any():
        return []
    idx = np.nonzero(ok)[0]
    a_v = A[idx] / SC
    lim = float(absmax)
    good = (np.abs(a_v) < lim)
    idx, a_v = idx[good], a_v[good]
    if len(idx) > maxhits:
        idx, a_v = idx[:maxhits], a_v[:maxhits]
    B = vals[1:1 + K]
    C = vals[2:2 + K]
    return [(base + int(i) * 16, float(x), float(B[i]) / SC, float(C[i]) / SC)
            for i, x in zip(idx.tolist(), a_v.tolist())]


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
        if si % 40 == 0:
            print("  seg %d/%d used %.0f MB hits %d  %.0fs"
                  % (si, len(segs), used, len(pts), time.time() - t0), flush=True)

    json.dump({"pid": pid, "t": time.time(), "used_mb": used, "absmax": absmax,
               "pts": pts}, open(out, "w", encoding="utf-8"))
    print("[done] %d 命中 / 扫了 %.0f MB / %.1fs -> %s"
          % (len(pts), used, time.time() - t0, out), flush=True)

    # 按 x 值分组：同一 x 附近若成对出现，很像「两个角色」
    groups = {}
    for h, A, B, C in pts:
        groups.setdefault(round(A, 2), []).append(h)
    print("[groups] 不同 A 值 %d 个" % len(groups), flush=True)
    for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:12]:
        print("  A=%8.2f  n=%d  %s" % (k, len(v), " ".join("0x%x" % x for x in v[:6])), flush=True)


if __name__ == "__main__":
    main()
