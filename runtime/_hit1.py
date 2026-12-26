# -*- coding: utf-8 -*-
"""判定框 + 敌方 CD：把 KHColliderCom / PlayerModel 的相关字段全部读出来。

背景（docs/COORD_Q32.md 第五节）：
  KHColliderCom 的 m_hurtPos*/m_hurtSize* 读出来是常量垃圾，
  怀疑真数据在 m_attackBoxes / m_lastAnimationBoxData / m_aabbs。

同时（m39355 的 P0-B）：PlayerModel +0x09b0 enemyCDConfig
与 +0x09b8 CanViewEnemyCD。

注意本仓库的 API（读错过一次）：
  · 没有 rd.read_u64 —— 用 IO.u64(rd, addr) 或 rd.read_u32(批量)
  · IO.dump 的签名是 dump(addr, names=None, clean=True, max_off=0x400, verbose, rd)
  · KI.fields(...) 返回 [(off, name), ...] 列表，不是 dict
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import klass_index as KI      # noqa: E402
import il2obj as IO           # noqa: E402
import action_mem as AM       # noqa: E402


def show_fields(name, pats=None):
    recs = KI.recs(name)
    print("\n=== %s  候选 %d 个 ===" % (name, len(recs)))
    for r in recs:
        kl = r["klass"]
        fs = KI.fields(name, klass=kl, clean=True)
        print("  klass=%#x  fields=%d" % (kl, len(fs)))
        for off, fn in fs:
            if pats and not any(p.lower() in (fn or "").lower() for p in pats):
                continue
            print("     +0x%04x  %s" % (off, fn))


def dump_masked(rd, addr, pats, label):
    print("\n--- %s  %#x ---" % (label, addr))
    if not addr:
        print("    (地址为空)")
        return []
    print("    klass = %s" % IO.kname(rd, addr))
    try:
        got = IO.dump(addr, max_off=0x1000, verbose=False, rd=rd)
    except Exception as e:
        print("    dump 失败: %s" % e)
        return []
    hit = []
    for off, fn, kind, val in got:
        if any(p.lower() in (fn or "").lower() for p in pats):
            print("    +0x%04x  %-42s %-4s %s" % (off, fn, kind, val))
            hit.append((off, fn, kind, val))
    if not hit:
        print("    （无匹配字段）")
    return hit


def raw_scan(rd, addr, lo, hi, step=8, label=""):
    print("\n--- %s 原始 %#x..%#x ---" % (label, addr + lo, addr + hi))
    n = (hi - lo) // step
    for i in range(n):
        off = lo + i * step
        try:
            q = IO.u64(rd, addr + off)
        except Exception:
            break
        lo32 = q & 0xffffffff
        f32 = struct.unpack("<f", struct.pack("<I", lo32))[0]
        q32 = (q if q < (1 << 63) else q - (1 << 64)) / 4294967296.0
        note = ""
        if q and IO._readable(rd, q):
            nm = IO.kname(rd, q)
            if nm:
                note = "-> [%s]" % nm
        print("    +0x%04x  q=%-22d f32=%-14.4f q32=%-14.4f %s"
              % (off, q, f32, q32, note))


def main():
    rd = KI.reader()
    acts = AM.actors(force=True)
    print("[actors]", ["%#x(ai=%d)" % (a, i) for a, i in acts])
    if len(acts) < 2:
        print("演员不足 2 个，先复位/召唤")
        return 2
    opp_addr = acts[0][0]
    self_addr = acts[1][0]

    comp = {}
    for tag, a in (("self", self_addr), ("opp", opp_addr)):
        offs = {"actionCom": 0x390, "damageCom": 0x398, "vkeyCom": 0x3A0,
                "statusCom": 0x3A8, "model": 0x388, "actorData": 0x070,
                "collider": 0x2B0, "move": 0x2A0, "motion": 0x298}
        comp[tag] = {k: IO.ptr(rd, a + o) for k, o in offs.items()}
        print("\n[%s] %#x" % (tag, a))
        for k, v in comp[tag].items():
            nm = IO.kname(rd, v) if v and IO._readable(rd, v) else ""
            print("   %-10s %#x  %s" % (k, v, nm))

    show_fields("KHColliderCom",
                pats=["box", "aabb", "hurt", "attack", "weapon", "frame", "anim", "size", "pos"])
    show_fields("PlayerModel", pats=["cd", "cool", "expire", "time"])

    for tag in ("self", "opp"):
        cc = comp[tag]["collider"]
        if cc:
            dump_masked(rd, cc, ["box", "aabb", "hurt", "attack", "weapon"],
                        tag + " collider")
            raw_scan(rd, cc, 0x90, 0x210, 8, tag + " collider")

    for tag in ("self", "opp"):
        pm = comp[tag]["model"]
        if pm:
            dump_masked(rd, pm, ["cd", "cool", "expire"], tag + " model CD")

    cc_opp = comp["opp"]["collider"]
    if cc_opp:
        print("\n>>> 发 skill1，采 6 拍 collider 的三个嫌疑字段")
        import nrtnet
        try:
            act = nrtnet.ActClient()
        except Exception as e:
            print("  ActClient 失败:", e)
            return 3
        t0 = time.time()
        act.send("act1 10")
        for _ in range(6):
            time.sleep(0.12)
            vals = [IO.u64(rd, cc_opp + o) for o in (0x98, 0x1c8, 0x1f8)]
            print("   t=%.2f  0x98=%#x  0x1c8=%#x  0x1f8=%#x"
                  % (time.time() - t0, vals[0], vals[1], vals[2]))
        act.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
