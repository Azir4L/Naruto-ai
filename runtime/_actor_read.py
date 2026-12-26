# -*- coding: utf-8 -*-
r"""顺着 il2cpp 类字段直读「血量 / 坐标」。

已确认的稳定事实（本机 il2cpp）：
  Il2CppClass: +0x10 name, +0x18 namespace, +0x58 parent klass, +0x80 fields 数组
  FieldInfo  : 32 字节/条  +0x00 name ptr, +0x08 type ptr, +0x10 parent, +0x18 int32 offset
  Il2CppObject: +0x00 klass ptr

已读出的关键字段（_klass_fields2.py）：
  KHActor            +0x0070 m_actorData   +0x0080 m_resID  +0x00f0 m_mapOffset
  KHPlayerActor      +0x0368 AI_Active     +0x03a8 m_statusCom
                     +0x0388 m_playerModel +0x0390 m_playerActionCom
  KHPositionComponent+0x0070 m_target      +0x0078 m_actorModel  +0x00b0 m_battleScene

本脚本做四件事：
  1) 清洗后的字段表（偏移严格递增，剔掉方法表混入）
  2) 从 KHPlayerActor 实例读 m_actorData → 打印该对象的类名与字段表 → 找满血 3105960
  3) 从 KHPositionComponent 实例读 m_actorModel → 打印类名与字段表 → 找像坐标的三元组
  4) 交叉核对：血量读出来之后，按一次技能看它是否下降

用法：py -u _actor_read.py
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
NAME_CACHE = {}


def rb(rd, addr, n):
    if addr < 0x1000 or addr > 0x7fffffffffff:
        return None
    try:
        b = rd.block_bin(addr, n)
    except Exception:
        return None
    return b if b and len(b) == n else None


def name_at(rd, addr, maxlen=80):
    if addr in NAME_CACHE:
        return NAME_CACHE[addr]
    v = None
    if 0x1000 < addr < 0x7fffffffffff:
        try:
            b = rd.block_bin(addr, maxlen)
        except Exception:
            b = None
        if b:
            z = b.find(b"\x00")
            if z >= 1:
                s = b[:z]
                if ID_RE.match(s):
                    v = s.decode("ascii")
    NAME_CACHE[addr] = v
    return v


def u64(rd, addr):
    b = rb(rd, addr, 8)
    return struct.unpack_from("<Q", b, 0)[0] if b else 0


def i32(rd, addr):
    b = rb(rd, addr, 4)
    return struct.unpack_from("<i", b, 0)[0] if b else None


def klass_name(rd, obj):
    k = u64(rd, obj)
    if k < 0x1000 or k > 0x7fffffffffff:
        return None, 0
    return name_at(rd, k + 0x10, 64), k


def parse_fields(rd, p, maxn=400):
    """清洗版：偏移必须严格递增，遇到不递增立即停（方法表混入的那段会被截断）。"""
    blob = rb(rd, p, 32 * maxn)
    if not blob:
        return []
    out = []
    prev = -1
    for i in range(0, len(blob) - 31, 32):
        fn = struct.unpack_from("<Q", blob, i)[0]
        ft = struct.unpack_from("<Q", blob, i + 8)[0]
        fo = struct.unpack_from("<i", blob, i + 24)[0]
        nm = name_at(rd, fn, 80)
        if nm is None or ft < 0x1000 or ft > 0x7fffffffffff:
            break
        if not (0 <= fo < 0x40000) or fo < prev:
            break
        out.append((nm, fo))
        prev = fo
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


def fields_of_obj(rd, obj):
    nm, k = klass_name(rd, obj)
    if not nm:
        return None, []
    flds = klass_fields(rd, k)
    # 合并父类字段（il2cpp 只列本类声明）
    parent = u64(rd, k + 0x58) if k else 0
    depth = 0
    seen = set()
    while parent > 0x1000 and depth < 6:
        pn = name_at(rd, parent + 0x10, 64)
        if not pn or pn in seen:
            break
        seen.add(pn)
        flds = klass_fields(rd, parent) + flds
        parent = u64(rd, parent + 0x58)
        depth += 1
    return nm, flds


def dump_fields(flds, limit=200):
    for nm, fo in flds[:limit]:
        print("        +0x%04x  %s" % (fo, nm))


def find_hp(rd, obj, span=0x800):
    blob = rb(rd, obj, span)
    if not blob:
        return []
    out = []
    for o in range(0, len(blob) - 8, 4):
        a = struct.unpack_from("<i", blob, o)[0]
        b = struct.unpack_from("<q", blob, o)[0]
        c = struct.unpack_from("<f", blob, o)[0]
        if a == HP_FULL or b == HP_FULL or abs(c - HP_FULL) < 0.5:
            out.append((o, a, b, c))
    return out


def find_xyz(rd, obj, span=0x600):
    blob = rb(rd, obj, span)
    if not blob:
        return []
    out = []
    for o in range(0, len(blob) - 12, 4):
        x, y, z = struct.unpack_from("<3f", blob, o)
        if (-9.0 < x < 9.0 and -6.0 < y < 6.0 and -6.0 < z < 6.0
                and (abs(x) > 0.01 or abs(z) > 0.01) and abs(y) > 0.01):
            out.append((o, x, y, z))
    return out


def main():
    pid = int(R.pid())
    print("pid %d  HP_FULL %d" % (pid, HP_FULL))
    rd = NR.open_reader()
    if int(rd.pid()) != pid:
        rd.set_pid(pid)
    import semantic as SEM
    try:
        # ---------- KHPlayerActor ----------
        kl, insts = SEM.klass_of("KHPlayerActor", top=1, limit=8)
        print("\nKHPlayerActor klass=%#x insts=%d" % (kl, len(insts)))
        actors = []
        for a in insts:
            ai = i32(rd, a + 0x368)
            st = u64(rd, a + 0x3a8)
            snm, _ = klass_name(rd, st) if st else (None, 0)
            ok = (ai in (0, 1)) and snm == "KHStatusComponent"
            print("  inst %#x  AI_Active=%s  m_statusCom=%#x[%s]  %s"
                  % (a, ai, st, snm, "★真实actor" if ok else "跳过"))
            if ok:
                actors.append(a)

        if not actors:
            print("\n没找到真实 actor，退出")
            return

        # ---------- 2) m_actorData ----------
        for a in actors[:2]:
            print("\n=== actor %#x 组件链 ===" % a)
            for off, label in ((0x388, "m_playerModel"), (0x390, "m_playerActionCom"),
                               (0x398, "m_playerDamageCom"), (0x3a0, "m_playerVKeyCom"),
                               (0x3a8, "m_statusCom")):
                p = u64(rd, a + off)
                nm, _ = klass_name(rd, p) if p else (None, 0)
                print("   +%#05x %-20s %#x  [%s]" % (off, label, p, nm))

            # KHActor.m_actorData 在 +0x70（父类字段）
            ad = u64(rd, a + 0x70)
            nm, flds = fields_of_obj(rd, ad) if ad else (None, [])
            print("\n   m_actorData = %#x  class=[%s]  字段 %d 条" % (ad, nm, len(flds)))
            dump_fields(flds, 80)
            hp = find_hp(rd, ad, 0x1000) if ad else []
            print("   满血命中: %s" % [(hex(o), x, y, round(z, 1)) for o, x, y, z in hp][:10])
            for o, x, y, z in hp[:6]:
                v = i32(rd, ad + o)
                print("      +0x%04x  int32=%s" % (o, v))

            # 也扫 actor 自身
            hp2 = find_hp(rd, a, 0x800)
            print("   actor 自身满血命中: %s" % [(hex(o), x) for o, x, y, z in hp2][:10])

        # ---------- 3) KHPositionComponent ----------
        k2, i2 = SEM.klass_of("KHPositionComponent", top=1, limit=4)
        print("\nKHPositionComponent klass=%#x insts=%d" % (k2, len(i2)))
        for obj in i2:
            nm, flds = fields_of_obj(rd, obj)
            print("\n  inst %#x class=[%s] 字段 %d 条" % (obj, nm, len(flds)))
            if nm != "KHPositionComponent":
                continue
            dump_fields(flds, 20)
            for off, label in ((0x70, "m_target"), (0x78, "m_actorModel"), (0xb0, "m_battleScene")):
                p = u64(rd, obj + off)
                pn, _ = klass_name(rd, p) if p else (None, 0)
                print("   +%#05x %-14s %#x [%s]" % (off, label, p, pn))
                if p and pn:
                    xyz = find_xyz(rd, p, 0x400)
                    print("       该对象像坐标的三元组 %d 个" % len(xyz))
                    for o, x, y, z in xyz[:6]:
                        print("         +0x%04x (%.4f, %.4f, %.4f)" % (o, x, y, z))
                    if pn in ("KHPlayerModel", "KHActorModel", "KHModel"):
                        _, mf = fields_of_obj(rd, p)
                        print("       字段表：")
                        dump_fields(mf, 40)
    finally:
        try:
            rd.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
