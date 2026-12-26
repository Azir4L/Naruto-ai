# -*- coding: utf-8 -*-
"""在给定地址附近粗探 il2cpp Klass：读 head，取 +0x10 的 name 指针，读字符串比对。
用法: py -u probe_klass.py <pid> <hexaddr> [span]
"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD

pid = int(sys.argv[1])
base = int(sys.argv[2], 16)
span = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x200

def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]

def cstr(pid, addr, n=64):
    b = MD.read(pid, addr, n)
    if not b:
        return None
    i = b.find(b"\x00")
    if i < 0:
        i = len(b)
    try:
        return b[:i].decode("utf-8", "replace")
    except Exception:
        return None

addr = base
end = base + span
while addr < end:
    b = MD.read(pid, addr, 0x30)
    if b and len(b) >= 0x30:
        namep = u64(b, 0x10)
        ns = None
        nm = None
        if 0x1000 < namep < 0x800000000000:
            nm = cstr(pid, namep, 64)
        ns = cstr(pid, u64(b, 0x18), 32) if u64(b, 0x18) else None
        if nm and nm.isprintable() and len(nm) > 2 and nm[0].isalpha():
            print("0x%x name=%r ns=%r" % (addr, nm, ns))
    addr += 0x10
print("[done]")
