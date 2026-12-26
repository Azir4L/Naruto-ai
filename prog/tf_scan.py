# -*- coding: utf-8 -*-
"""单趟扫描定位角色 Transform（float 布局 + y 站立高度带），只读一次全量，不触发 TP。
判据（nrtunity 同款 + 站立高度带）：
  w[0..3] 四元数 |q|^2 ~= 1
  w[4..6] 位置，x/z 在竞技场内，y 在 STAND_Y 带
  w[7..9] 缩放三分量都接近 1
用法: py -u tf_scan.py <pid> [--y0 -3.2] [--y1 -2.2] [--budget 2600]
"""
import sys, os, struct
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

CH = 8 * 1048576


def argf(name, dflt):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return float(sys.argv[i + 1])
    return dflt


def main():
    pid = int(sys.argv[1])
    y0 = argf("--y0", -3.4)
    y1 = argf("--y1", -2.0)
    ax = argf("--ax", 12.0)
    az = argf("--az", 8.0)
    budget = argf("--budget", 2600.0)
    rows = KR.maps_rows(pid)
    segs = []
    for lo, hi, perm, name in rows:
        if not perm.startswith("rw"):
            continue
        if name:
            continue
        if (hi - lo) < 1 * 1048576:
            continue
        segs.append((lo, hi))
    segs.sort()
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[plan] %d 段 / %.0f MB  y=[%.2f,%.2f] x+-%.1f z+-%.1f" % (len(segs), total, y0, y1, ax, az))

    used = 0.0
    out = []
    for lo, hi in segs:
        if used > budget:
            print("[stop] 预算 %.0f MB 用尽（已扫 %.0f）" % (budget, used))
            break
        a = lo
        while a < hi:
            n = min(CH, hi - a)
            b = MD.read(pid, a, n)
            if b and len(b) >= 40:
                cnt = (len(b) - 40) // 4 + 1
                w = np.frombuffer(b[:cnt * 4 + 36], dtype="<f4")
                q2 = w[0::1]
                # 逐位置向量化：窗口起点 i，需 i..i+9
                m = cnt
                base = np.lib.stride_tricks.sliding_window_view(w, 10)[:m]
                qq = (base[:, 0] ** 2 + base[:, 1] ** 2 + base[:, 2] ** 2 + base[:, 3] ** 2)
                ok = (qq > 0.96) & (qq < 1.04)
                if ok.any():
                    yy = base[:, 5]
                    xx = base[:, 4]
                    zz = base[:, 6]
                    ok &= (yy > y0) & (yy < y1)
                    ok &= (np.abs(xx) < ax) & (np.abs(zz) < az)
                    ok &= (np.abs(base[:, 7] - 1) < 0.2) & (np.abs(base[:, 8] - 1) < 0.2) & (np.abs(base[:, 9] - 1) < 0.2)
                    idx = np.where(ok)[0]
                    for i in idx.tolist():
                        out.append((a + i * 4, float(xx[i]), float(yy[i]), float(zz[i])))
            a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] @0x%x" % lo)
            break
    print("[hits] %d 个候选（扫了 %.0f MB）" % (len(out), used))
    for addr, x, y, z in out[:120]:
        print("  0x%x  (%.4f, %.4f, %.4f)  pos@0x%x" % (addr, x, y, z, addr + 0x10))
    if len(out) > 120:
        print("  ... 还有 %d 个" % (len(out) - 120))


if __name__ == "__main__":
    main()
