# -*- coding: utf-8 -*-
"""纯 dd 通道定位 klass：先找类名字符串，再找指向它的指针，再用 name 指针自校验。
用法:
  py -u find_klass2.py <pid> <className> [max_mb]
只读 /proc/pid/mem（mem_dd → toybox dd），不做整堆 4MB 连续 vread，不调 nrtclass。
"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

CH = 8 * 1048576


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def cstr(pid, addr, n=64):
    if not addr:
        return None
    b = MD.read(pid, addr, n)
    if not b:
        return None
    i = b.find(b"\x00")
    if i < 0:
        i = len(b)
    return b[:i].decode("utf-8", "replace")


def segs(pid):
    rows = KR.maps_rows(pid)
    out = []
    for lo, hi, perm, name in rows:
        if not perm.startswith("rw"):
            continue
        if name:
            continue
        sz = hi - lo
        if sz < 1024 * 1024:
            continue
        out.append((sz, lo, hi))
    out.sort(reverse=True)
    return out


def scan_seg_str(pid, lo, hi, target):
    hits = []
    a = lo
    while a < hi:
        n = min(CH, hi - a)
        b = MD.read(pid, a, n)
        if b:
            p = 0
            while True:
                i = b.find(target, p)
                if i < 0:
                    break
                hits.append(a + i)
                p = i + 1
        a += n
    return hits


def scan_seg_ptr(pid, lo, hi, val):
    hits = []
    pat = struct.pack("<Q", val)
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
    max_mb = float(sys.argv[3]) if len(sys.argv) > 3 else 400.0
    target = (name + "\x00").encode()
    ss = segs(pid)
    print("[segs] %d 匿名 rw 段，top: %s" % (len(ss), [(round(s / 1048576.0, 1), hex(lo)) for s, lo, hi in ss[:4]]))
    budget = max_mb * 1048576
    used = 0
    found = []
    for sz, lo, hi in ss:
        if used > budget:
            print("[stop] 读预算用尽 %.0f MB" % (used / 1048576.0))
            break
        if not MD.alive(pid):
            print("[dead] 进程已消失")
            return
        hs = scan_seg_str(pid, lo, hi, target)
        used += sz
        if hs:
            print("[str] 0x%x-0x%x %.1f MB -> %d 个 %r 字符串 %s" % (lo, hi, sz / 1048576.0, len(hs), name, [hex(x) for x in hs[:8]]))
            for sa in hs[:4]:
                ph = scan_seg_ptr(pid, lo, hi, sa)
                print("   [ptr] str=0x%x -> %d 引用 %s" % (sa, len(ph), [hex(x) for x in ph[:8]]))
                for h in ph[:12]:
                    for ofs in (0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40):
                        kl = h - ofs
                        b = MD.read(pid, kl, 0x30)
                        if not b or len(b) < 0x30:
                            continue
                        nm = cstr(pid, u64(b, 0x10), 64)
                        if nm == name:
                            ns = cstr(pid, u64(b, 0x18), 32)
                            print("   -> klass=0x%x off_from_ptr=0x%x off_from_seg=0x%x ns=%r" % (kl, ofs, kl - lo, ns))
                            found.append(kl)
    if found:
        print("[OK] klass=%s" % [hex(x) for x in found[:3]])
    else:
        print("[MISS] 未定位到 %s" % name)


if __name__ == "__main__":
    main()
