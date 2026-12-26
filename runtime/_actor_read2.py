# -*- coding: utf-8 -*-
r"""沿 KHPlayerActor 的组件链，用「满血常数 3105960」定位真实血量字段。

修复的关键 bug（对比 _actor_read.py）：
  `name_at(addr)` 的 addr 必须是**字符串本身**的地址。
  Il2CppClass 的 +0x10 存的是 **指向 name 字符串的指针**，
  所以正确写法是 `name_at(u64(rd, klass+0x10))`，不能写 `name_at(klass+0x10)`。

本脚本：
  1) 找出 AI_Active ∈ {0,1} 且 m_statusCom 的 klass 名为 KHStatusComponent 的真实 actor
  2) 对 actor 的每个组件指针（m_actorData/m_playerModel/m_playerActionCom/
     m_playerDamageCom/m_playerVKeyCom/m_statusCom）读对象头 → 打印类名
  3) 在每个组件对象 0x2000 字节内扫 int32 == 3105960（及 int64），打印偏移 + 字段名
  4) 打印命中偏移对应的字段名（从该类及其父类的 fields 表查）

用法：py -u _actor_read2.py
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrtread as NR          # noqa: E402
import relaunch as R          # noqa: E402

ID_RE = re.compile(rb"^[A-Za-z_<][A-Za-z0-9_<>`.,\[\] ]{0,63}$")
HP_FULL = 3105960
SCAN_SPAN = 0x2000
PTRS = [(0x0070, "m_actorData"), (0x0378, "AIGameObject"), (0x0388, "m_playerModel"),
        (0x0390, "m_playerActionCom"), (0x0398, "m_playerDamageCom"),
        (0x03a0, "m_playerVKeyCom"), (0x03a8, "m_statusCom")]
_NC = {}


def rb(rd, addr, n):
    if addr < 0x1000 or addr > 0x7fffffffffff:
        return None
    try:
        b = rd.block_bin(addr, n)
    except Exception:
        return None
    return b if b and len(b) == n else None


def u64(rd, addr):
    b = rb(rd, addr, 8)
    return struct.unpack_from("<Q", b, 0)[0] if b else 0


def i32(rd, addr):
    b = rb(rd, addr, 4)
    return struct.unpack_from("<i", b, 0)[0] if b else None


def cstr(rd, saddr, maxlen=80):
    if saddr in _NC:
        return _NC[saddr]
    v = None
    if 0x1000 < saddr < 0x7fffffffffff:
        try:
            b = rd.block_bin(saddr, maxlen)
        except Exception:
            b = None
        if b:
            z = b.find(b"\x00")
            if z >= 1:
                s = b[:z]
                if ID_RE.match(s):
                    v = s.decode("ascii")
    _NC[saddr] = v
    return v


def klass_name(rd, obj):
    """obj 头 8 字节是 Il2CppClass*；klass+0x10 是 name 指针。"""
    k = u64(rd, obj)
    if k < 0x1000 or k > 0x7fffffffffff:
        return None, 0
    if k in _NC:
        return _NC[k], k
    np = u64(rd, k + 0x10)
    nm = cstr(rd, np, 64) if np else None
    _NC[k] = nm
    return nm, k


def parse_fields(rd, p, maxn=300):
    blob = rb(rd, p, 32 * maxn)
    if not blob:
        return []
    out = []
    for i in range(0, len(blob) - 31, 32):
        fn = struct.unpack_from("<Q", blob, i)[0]
        ft = struct.unpack_from("<Q", blob, i + 8)[0]
        fo = struct.unpack_from("<i", blob, i + 24)[0]
        nm = cstr(rd, fn, 80)
        if nm is None or ft < 0x1000 or ft > 0x7fffffffffff:
            break
        if not (0 <= fo < 0x40000):
            break
        out.append((nm, fo))
    return out


def klass_fields(rd, klass):
    hdr = rb(rd, klass, 0x240)
    if not hdr:
        return []
    best = []
    for off in range(0, 0x240, 8):
        p = struct.unpack_from("<Q", hdr, off)[0]
        if p < 0x1000 or p > 0x7fffffffffff or (p & 7):
            continue
        f = parse_fields(rd, p)
        if len(f) > len(best):
            best = f
    return best


def all_fields(rd, klass):
    """本类 + 祖先类字段（il2cpp 的 fields 只列本类声明）。"""
    out = []
    k = klass
    for _ in range(8):
        if k < 0x1000:
            break
        out = klass_fields(rd, k) + out
        par = u64(rd, k + 0x58)
        if par == k:
            break
        k = par
    return out


def nearest_field(flds, off):
    cand = [(abs(fo - off), nm, fo) for nm, fo in flds]
    if not cand:
        return None
    cand.sort()
    return cand[0] if cand[0][0] <= 0x20 else None


def scan_hp(rd, obj):
    blob = rb(rd, obj, SCAN_SPAN)
    if not blob:
        return []
    hits = []
    for o in range(0, len(blob) - 8, 4):
        a = struct.unpack_from("<i", blob, o)[0]
        if a != HP_FULL:
            continue
        bb = struct.unpack_from("<q", blob, o)[0]
        nxt = struct.unpack_from("<i", blob, o + 4)[0]
        hits.append((o, a, bb, nxt))
    return hits


def main():
    pid = int(R.pid())
    print("pid %d  HP_FULL %d (0x%X)" % (pid, HP_FULL, HP_FULL))
    rd = NR.open_reader()
    if int(rd.pid()) != pid:
        rd.set_pid(pid)
    import semantic as SEM
    try:
        kl, insts = SEM.klass_of("KHPlayerActor", top=1, limit=8)
        print("\nKHPlayerActor klass=%#x insts=%d" % (kl, len(insts)))
        actors = []
        for a in insts:
            ai = i32(rd, a + 0x368)
            st = u64(rd, a + 0x3a8)
            snm, _ = klass_name(rd, st) if st else (None, 0)
            ok = (ai in (0, 1)) and snm == "KHStatusComponent"
            print("  inst %#x  AI_Active=%s  statusCom=%#x[%s]  %s"
                  % (a, ai, st, snm, "★" if ok else "skip"))
            if ok:
                actors.append(a)
        if not actors:
            print("\n没有真实 actor")
            return

        for a in actors[:2]:
            print("\n========== actor %#x ==========" % a)
            for off, label in PTRS:
                p = u64(rd, a + off)
                nm, k = klass_name(rd, p) if p else (None, 0)
                print("\n  +%#05x %-20s %#x  class=[%s] klass=%#x"
                      % (off, label, p, nm, k))
                if not p or not nm:
                    continue
                hits = scan_hp(rd, p)
                if hits:
                    flds = all_fields(rd, k)
                    print("      ★ 满血命中 %d 处" % len(hits))
                    for o, _a, _b, nxt in hits[:8]:
                        nf = nearest_field(flds, o)
                        print("        +0x%04x  int32=%d  next int32=%d   字段=%s"
                              % (o, HP_FULL, nxt,
                                 ("%s(+0x%x)" % (nf[1], nf[2])) if nf else "?"))
                else:
                    print("      满血未命中（扫 0x%X 字节）" % SCAN_SPAN)
                flds = all_fields(rd, k)
                if flds:
                    print("      字段 %d 条：%s" % (len(flds),
                          ", ".join("%s@%#x" % (n, o) for n, o in flds[:26])))
    finally:
        try:
            rd.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
