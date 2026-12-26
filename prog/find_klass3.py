# -*- coding: utf-8 -*-
"""在指定段里找类名字符串 + 指向它的指针 + 反推 klass（纯 dd 通道）。
用法:
  py -u find_klass3.py <pid> <seg_lo_hex> <seg_hi_hex> <className> [className2 ...]
"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD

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
    lo = int(sys.argv[2], 16)
    hi = int(sys.argv[3], 16)
    names = sys.argv[4:]
    print("[seg] 0x%x-0x%x %.1f MB" % (lo, hi, (hi - lo) / 1048576.0))
    for name in names:
        target = (name + "\x00").encode()
        hs = scan(pid, lo, hi, target)
        print("[str] %r -> %d 个 %s" % (name, len(hs), [hex(x) for x in hs[:8]]))
        if not MD.alive(pid):
            print("[dead] 进程消失")
            return
        for sa in hs[:3]:
            ph = scan(pid, lo, hi, struct.pack("<Q", sa))
            print("  [ptr] 0x%x -> %d 个 %s" % (sa, len(ph), [hex(x) for x in ph[:8]]))
            for h in ph[:12]:
                for ofs in (0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40):
                    kl = h - ofs
                    b = MD.read(pid, kl, 0x30)
                    if not b or len(b) < 0x30:
                        continue
                    if cstr(pid, u64(b, 0x10), 64) == name:
                        print("  -> klass=0x%x off_from_seg=0x%x ns=%r" % (kl, kl - lo, cstr(pid, u64(b, 0x18), 32)))
        if not MD.alive(pid):
            print("[dead] 进程消失")
            return
    print("[done]")


if __name__ == "__main__":
    main()
