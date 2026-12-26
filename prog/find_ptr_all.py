# -*- coding: utf-8 -*-
"""在所有匿名 rw 段里找指向指定地址的 8 字节指针（纯 dd 通道）。
用法: py -u find_ptr_all.py <pid> <hexaddr> [min_mb] [budget_mb]
"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

CH = 8 * 1048576


def main():
    pid = int(sys.argv[1])
    val = int(sys.argv[2], 16)
    min_mb = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    budget = float(sys.argv[4]) if len(sys.argv) > 4 else 2600.0
    pat = struct.pack("<Q", val)
    rows = KR.maps_rows(pid)
    segs = []
    for lo, hi, perm, name in rows:
        if not perm.startswith("rw"):
            continue
        if name:
            continue
        if (hi - lo) < min_mb * 1048576:
            continue
        segs.append((lo, hi))
    segs.sort()
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[plan] %d 段 / %.0f MB，找指针 0x%x" % (len(segs), total, val))
    used = 0.0
    for lo, hi in segs:
        if used > budget:
            print("[stop] 预算用尽")
            break
        a = lo
        seg_hits = []
        while a < hi:
            n = min(CH, hi - a)
            b = MD.read(pid, a, n)
            if b:
                p = 0
                while True:
                    i = b.find(pat, p)
                    if i < 0:
                        break
                    seg_hits.append(a + i)
                    p = i + 1
            a += n
            used += n / 1048576.0
        if seg_hits:
            print("  [hit] 0x%x-0x%x -> %d 个 %s" % (lo, hi, len(seg_hits), [hex(x) for x in seg_hits[:10]]))
        if not MD.alive(pid):
            print("[dead] @0x%x" % lo)
            break
    print("[done] 扫了 %.0f MB" % used)


if __name__ == "__main__":
    main()
