# -*- coding: utf-8 -*-
"""逐段搜索类名字符串，打印每段耗时与命中（纯 dd 通道，用于定位 il2cpp metadata 段）。
用法: py -u seg_str_scan.py <pid> <className> [min_mb]
"""
import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

CH = 8 * 1048576


def scan(pid, lo, hi, pat):
    hits = []
    a = lo
    while a < hi:
        n = min(CH, hi - a)
        b = MD.read(pid, a, n)
        if b:
            p = 0
            while True:
                i = b.find(pat, p)
                if i < 0:
                    break
                hits.append(a + i)
                p = i + 1
        a += n
    return hits


def main():
    pid = int(sys.argv[1])
    name = sys.argv[2]
    min_mb = float(sys.argv[3]) if len(sys.argv) > 3 else 64.0
    pat = (name + "\x00").encode()
    rows = KR.maps_rows(pid)
    segs = []
    for lo, hi, perm, nm in rows:
        if not perm.startswith("rw"):
            continue
        if nm:
            continue
        if (hi - lo) < min_mb * 1048576:
            continue
        segs.append((lo, hi))
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[plan] %d 段 / %.0f MB" % (len(segs), total))
    t0 = time.time()
    for lo, hi in segs:
        t = time.time()
        hs = scan(pid, lo, hi, pat)
        dt = time.time() - t
        print("  0x%x-0x%x %6.1f MB  %.2fs  hits=%d %s" % (lo, hi, (hi - lo) / 1048576.0, dt, len(hs), [hex(x) for x in hs[:4]]))
        if not MD.alive(pid):
            print("[dead] 进程消失，停在 0x%x" % lo)
            return
    print("[done] %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
