# -*- coding: utf-8 -*-
"""按「元数据段基址 + 类名偏移」定位 klass，并用 name 指针自校验。
用法:
  py -u find_klass.py <pid> [name_offset_hex] [--scan]
不给偏移时，在候选 metadata 段里扫 name 字符串找 &klass->name 指针（纯 dd，不调 nrtclass）。
"""
import sys, os, struct, re, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD
import klass_rebase as KR

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")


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
    try:
        s = b[:i].decode("utf-8", "replace")
    except Exception:
        return None
    return s


def check(pid, klass, want):
    b = MD.read(pid, klass, 0x30)
    if not b or len(b) < 0x30:
        return None
    nm = cstr(pid, u64(b, 0x10), 64)
    ns = cstr(pid, u64(b, 0x18), 32)
    return (nm, ns)


def main():
    pid = int(sys.argv[1])
    args = [a for a in sys.argv[2:]]
    scan = "--scan" in args
    args = [a for a in args if not a.startswith("--")]

    rows = KR.maps_rows(pid)
    print("[maps] %d segs" % len(rows))
    cands = [r for r in rows if r[0] >= 0x700000000000 and (r[1] - r[0]) >= 100 * 1024 * 1024]
    for r in cands:
        print("  seg 0x%x-0x%x %.1f MB %r" % (r[0], r[1], (r[1] - r[0]) / 1048576.0, r[3]))

    if args:
        seg_lo = int(args[0], 16)
        off = int(args[1], 16)
        klass = seg_lo + off
        print("[try] seg=0x%x off=0x%x klass=0x%x -> %r" % (seg_lo, off, klass, check(pid, klass, "KHTransform")))
        return

    # 扫描式：在候选段里找 "KHTransform\0" 字符串，再找指向它的 8 字节指针
    target = b"KHTransform\x00"
    for r in cands:
        lo, hi = r[0], r[1]
        # 1) 找字符串
        strs = []
        addr = lo
        step = 8 * 1048576
        while addr < hi:
            n = min(step, hi - addr)
            b = MD.read(pid, addr, n)
            if b:
                p = 0
                while True:
                    i = b.find(target, p)
                    if i < 0:
                        break
                    strs.append(addr + i)
                    p = i + 1
            addr += n
        print("[str] 0x%x 段命中 %d 个 KHTransform 字符串 %s" % (lo, len(strs), [hex(x) for x in strs[:6]]))
        if not strs:
            continue
        # 2) 扫全段找指针
        for sa in strs:
            hits = []
            addr = lo
            while addr < hi:
                n = min(step, hi - addr)
                b = MD.read(pid, addr, n)
                if b:
                    p = 0
                    while True:
                        i = b.find(struct.pack("<Q", sa), p)
                        if i < 0:
                            break
                        hits.append(addr + i)
                        p = i + 1
                addr += n
            print("  [ptr] str=0x%x 引用 %d 个 %s" % (sa, len(hits), [hex(x) for x in hits[:6]]))
            for h in hits[:8]:
                for ofs in (0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40):
                    kl = h - ofs
                    got = check(pid, kl, "KHTransform")
                    if got and got[0] == "KHTransform":
                        print("    -> klass=0x%x off=0x%x ns=%r  (segment_off=0x%x)" % (kl, ofs, got[1], kl - lo))


if __name__ == "__main__":
    main()
