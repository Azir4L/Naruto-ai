# -*- coding: utf-8 -*-
r"""自动探测 Il2CppClass 的 fields 数组偏移，并打印类里所有字段名 + 偏移。

思路（不硬编码任何偏移，靠数据自证）：
  对 klass[0:0x220] 的每个 8 字节槽，把值当指针 P，读 P 处 0x800 字节，
  按 32 字节一条 FieldInfo 解析，字段布局按 il2cpp 通用定义：
        +0x00  const char* name
        +0x08  const Il2CppType* type
        +0x10  Il2CppClass* parent
        +0x18  int32 offset   （+0x1c token）
  判据：连续 >= 5 条同时满足
        · name 指针可读、是 [A-Za-z_<][A-Za-z0-9_<>`.]{0,47}
        · type 指针落在可读区、非 0
        · 0 <= offset < 0x20000
  命中最多条的那个槽就是 fields。

用法：py -u _klass_fields2.py [类名 ...]
  默认查：KHPlayerActor KHActor KHPositionComponent KHStatusComponent HealthBar
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrtread as NR          # noqa: E402
import relaunch as R          # noqa: E402

ID_RE = re.compile(rb"^[A-Za-z_<][A-Za-z0-9_<>`.,\[\] ]{0,47}$")
DEFAULT = ["KHPlayerActor", "KHActor", "KHPositionComponent", "KHStatusComponent",
           "HealthBar"]


def rb(rd, addr, n):
    if addr < 0x1000 or addr > 0x7fffffffffff:
        return None
    try:
        b = rd.block_bin(addr, n)
    except Exception:
        return None
    return b if b and len(b) == n else None


def name_at(rd, addr, maxlen=64):
    if addr < 0x1000 or addr > 0x7fffffffffff:
        return None
    try:
        b = rd.block_bin(addr, maxlen)
    except Exception:
        return None
    if not b:
        return None
    z = b.find(b"\x00")
    if z < 1:
        return None
    s = b[:z]
    if not ID_RE.match(s):
        return None
    return s.decode("ascii")


def parse_fields(rd, p, maxn=64):
    blob = rb(rd, p, 32 * maxn)
    if not blob:
        return []
    out = []
    for i in range(0, 32 * maxn, 32):
        fname = struct.unpack_from("<Q", blob, i)[0]
        ftype = struct.unpack_from("<Q", blob, i + 8)[0]
        fpar = struct.unpack_from("<Q", blob, i + 16)[0]
        foff = struct.unpack_from("<i", blob, i + 24)[0]
        nm = name_at(rd, fname, 64)
        if nm is None:
            break
        if ftype < 0x1000 or ftype > 0x7fffffffffff:
            break
        if not (0 <= foff < 0x20000):
            break
        out.append((nm, foff, ftype, fpar))
    return out


def scan_class(rd, klass, cls_name):
    print("\n=== %s  klass=%#x ===" % (cls_name, klass))
    hdr = rb(rd, klass, 0x240)
    if not hdr:
        print("  klass 不可读")
        return None
    nm_ptr = None
    for off in range(0, 0x80, 8):
        p = struct.unpack_from("<Q", hdr, off)[0]
        if name_at(rd, p, 48) == cls_name:
            nm_ptr = off
            break
    print("  name@+%s  %s" % (hex(nm_ptr) if nm_ptr is not None else "?",
                              "OK" if nm_ptr is not None else "未找到"))
    best = (0, None, [])
    for off in range(0, 0x240, 8):
        p = struct.unpack_from("<Q", hdr, off)[0]
        if p < 0x1000 or p > 0x7fffffffffff or (p & 7):
            continue
        flds = parse_fields(rd, p)
        if len(flds) > len(best[2]):
            best = (off, p, flds)
    off, p, flds = best
    if len(flds) < 3:
        print("  没探到 fields 数组（最佳 %d 条 @+%#x）" % (len(flds), off))
        return None
    print("  ★ fields@+%#x -> %#x  %d 条" % (off, p, len(flds)))
    for nm, fo, _t, _p in flds:
        print("       +0x%04x  %s" % (fo, nm))
    return flds


def main():
    names = sys.argv[1:] or DEFAULT
    pid = int(R.pid())
    print("pid %d" % pid)
    rd = NR.open_reader()
    if int(rd.pid()) != pid:
        rd.set_pid(pid)
    try:
        import semantic as SEM
        for nm in names:
            try:
                kl, insts = SEM.klass_of(nm, top=1, limit=3)
            except Exception as e:
                print("\n%s: klass_of 失败 %s" % (nm, e))
                continue
            if not kl:
                print("\n%s: 找不到类" % nm)
                continue
            print("\n%s: klass=%#x insts=%d" % (nm, kl, len(insts)))
            scan_class(rd, kl, nm)
    finally:
        try:
            rd.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
