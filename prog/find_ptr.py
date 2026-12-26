# -*- coding: utf-8 -*-
"""给字符串地址找 8 字节指针引用，并反推 klass（校验 +0x10 的 name 指针）。
用法: py -u find_ptr.py <pid> <seg_lo_hex> <seg_hi_hex> <str_addr_hex> [seg_lo2 seg_hi2 ...]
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
    str_addr = int(sys.argv[2], 16)
    ranges = []
    rest = sys.argv[3:]
    for i in range(0, len(rest), 2):
        ranges.append((int(rest[i], 16), int(rest[i + 1], 16)))
    pat = struct.pack("<Q", str_addr)
    for lo, hi in ranges:
        ph = scan(pid, lo, hi, pat)
        print("[ptr] range 0x%x-0x%x -> %d 个 %s" % (lo, hi, len(ph), [hex(x) for x in ph[:10]]))
        for h in ph[:12]:
            for ofs in (0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40, 0x48, 0x50):
                kl = h - ofs
                b = MD.read(pid, kl, 0x30)
                if not b or len(b) < 0x30:
                    continue
                nm = cstr(pid, u64(b, 0x10), 64)
                if nm and nm[:2].isprintable() and len(nm) > 2 and nm[0].isalpha():
                    print("   0x%x off=0x%x name=%r ns=%r" % (kl, ofs, nm, cstr(pid, u64(b, 0x18), 32)))
        if not MD.alive(pid):
            print("[dead]")
            return
    print("[done]")


if __name__ == "__main__":
    main()
