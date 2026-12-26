# -*- coding: utf-8 -*-
"""il2obj.py —— 按 il2cpp 类名 + 字段名直读对象字段（本项目「按名字直读」的总入口）

依赖 `klass_index.py` 建的类型索引（klass+0x10 名 / +0x80 字段表 / +0x40,+0x48 self 双指针）。

用法：
    import il2obj as IO
    IO.dump(actor_addr)                    # 打印某对象的全部实例字段
    IO.dump(actor_addr, names=["curHP"])   # 只看指定字段
    IO.vec3(obj, "m_position")             # 读 float 三元组
    IO.walk(obj, ["+0x390", "+0x38"])      # 顺着组件链走：每层读指针
    IO.cls("KHPositionComponent")          # 打印类字段表

字段类型判定（无 type 表时的经验法则）：
  * 值落在 maps 的可读区间 → 指针，尽量解出目标对象的类名
  * int32 能解释成 0.0001..1e6 的 float（且不是 0/极小整数） → 同时打印 f32
  * 其余按 int32 显示
"""
import os
import struct
import sys

import klass_index as KI
import nrtread as NR

# 已知字段偏移（实测确认，见 docs/IL2CPP_REFLECTION.md）
ACTOR_AI_ACTIVE = 0x368
ACTOR_ACTION_COM = 0x390
ACTOR_STATUS_COM = 0x3A8
ACTOR_MODEL = 0x388
ACTOR_VKEY_COM = 0x3A0
ACTOR_DAMAGE_COM = 0x398
ACTOR_DATA = 0x070

AC_CURRENT = 0x38
AC_PREV = 0x40
A_ACTION_ID = 0x4C
A_ACTION_TYPE = 0x50
A_FLAG = 0x54

HP_CUR = 0x18
HP_TOTAL = 0x20


def reader():
    return NR.open_reader()


def u64(rd, a):
    return struct.unpack("<Q", rd.block_bin(a, 8))[0]


def i32(rd, a):
    return struct.unpack("<i", rd.block_bin(a, 4))[0]


def f32(rd, a):
    return struct.unpack("<f", rd.block_bin(a, 4))[0]


def vec3(rd, a):
    return struct.unpack("<3f", rd.block_bin(a, 12))


def ptr(rd, a):
    try:
        return u64(rd, a)
    except Exception:
        return 0


def kname(rd, obj):
    """对象的类名：obj+0 -> klass*；klass+0x10 -> char* 指针；再解一层"""
    try:
        k = u64(rd, obj)
        np_ = u64(rd, k + KI.K_NAME)
        return KI.cstr(rd, np_, 96)
    except Exception:
        return ""


def klass_of(rd, obj):
    try:
        return u64(rd, obj)
    except Exception:
        return 0


def _readable(rd, a, segs=None):
    if not (0x1000 < a < 0x800000000000):
        return False
    s = KI.seg_of(segs or _segs(rd), a)
    return bool(s) and "r" in s[2]


_CACHE_SEGS = {}


def _segs(rd):
    key = rd.pid()
    if key not in _CACHE_SEGS:
        _CACHE_SEGS[key] = KI.maps(rd)
    return _CACHE_SEGS[key]


def reload_segs(rd=None):
    _CACHE_SEGS.clear()


def dump(addr, names=None, clean=True, max_off=0x400, verbose=True, rd=None):
    """打印对象 addr 的全部实例字段（按 klass_index 的字段表）。返回 [(off, name, kind, val)]"""
    own = rd is None
    if own:
        rd = reader()
    cls = kname(rd, addr)
    rec = [r for r in KI.recs(cls)]
    klass = klass_of(rd, addr)
    fl = KI.fields(cls, klass=klass) if rec else []
    if not fl and rec:
        fl = KI.fields(cls)
    out = []
    for off, fn in fl:
        if off > max_off:
            continue
        if names and fn not in names:
            continue
        a = addr + off
        try:
            q = u64(rd, a)
            v4 = i32(rd, a)
            vf = struct.unpack("<f", struct.pack("<i", v4))[0]
        except Exception:
            continue
        if _readable(rd, q):
            tgt = kname(rd, q)
            kind, val = "ptr", "%#x%s" % (q, (" [%s]" % tgt) if tgt else "")
        elif vf == vf and abs(vf) > 1e-6 and abs(vf) < 1e6 and abs(vf - round(vf)) > 1e-6:
            kind, val = "f32", "%.4f" % vf
        else:
            kind, val = "i32", str(v4)
        out.append((off, fn, kind, val))
    if verbose:
        print("=== %s @ %#x  (%d 字段) ===" % (cls or "?", addr, len(out)))
        for off, fn, kind, val in out:
            print("   +%#06x  %-42s %-4s %s" % (off, fn, kind, val))
    if own:
        rd.close()
    return out


def walk(chain, rd=None, verbose=True):
    """顺着组件链走：chain = [(offset, label), ...]，返回最终对象地址"""
    own = rd is None
    if own:
        rd = reader()
    cur = None
    for off, label in chain:
        if cur is None:
            return None
        nxt = ptr(rd, cur + off)
        if verbose:
            print("   %-28s +%#06x -> %#x  [%s]" % (label, off, nxt, kname(rd, nxt) if nxt else ""))
        cur = nxt
    if own:
        rd.close()
    return cur


def cls(name, verbose=True):
    """打印类字段表，返回 (klass, [(off, name)...])"""
    k, fl = KI.pick(name)
    if verbose:
        print("=== %s  klass=%s  fields=%d ===" % (
            name, ("%#x" % k) if k else None, len(fl)))
        for off, fn in fl:
            print("   +%#06x %s" % (off, fn))
    return k, fl


def find_instances(klass, rd=None, limit=8, segs_budget=None):
    """在对象堆里找 obj+0x00 == klass 的实例。

    ★ 全内存扫很慢（4 GB / 分钟级），只在必须时用；优先用组件链拿地址。
    """
    own = rd is None
    if own:
        rd = reader()
    segs = _segs(rd)
    cands = [(lo, hi) for lo, hi, p, nm in segs
             if "r" in p and "w" in p and (hi - lo) >= 4 * 1024 * 1024]
    cands.sort(key=lambda x: -(x[1] - x[0]))
    if segs_budget:
        cands = cands[:segs_budget]
    tgt = struct.pack("<Q", klass)
    out = []
    for lo, hi in cands:
        n = hi - lo
        buf = bytearray(n)
        off = 0
        ok = True
        while off < n:
            m = min(224 * 1024, n - off)
            try:
                b = rd.block_bin(lo + off, m)
                buf[off:off + len(b)] = b
            except Exception:
                ok = False
            off += m
        if not ok:
            continue
        i = buf.find(tgt)
        while i >= 0:
            if i % 8 == 0:
                out.append(lo + i)
                if len(out) >= limit:
                    if own:
                        rd.close()
                    return out
            i = buf.find(tgt, i + 1)
    if own:
        rd.close()
    return out


if __name__ == "__main__":
    import relaunch as R
    p = R.pid()
    print("pid", p, " klass_index", KI.load().get("pid"))
    if not KI.alive() and (not KI.load().get("names")):
        print("[!] 先跑 klass_index.py --force")
        sys.exit(1)
    for nm in ("KHPlayerActor", "KHPositionComponent", "ActorModel", "PlayerModel"):
        try:
            cls(nm)
        except Exception as e:
            print("  %s: %s" % (nm, e))
