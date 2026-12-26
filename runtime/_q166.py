# -*- coding: utf-8 -*-
"""SkillModel：+0x80 的 fields 指针解出 0 条（该类的 fields 数组不在 +0x80）。
改用 _klass_fields2.py 的办法：扫 klass 头 0x240 每个 8 字节槽当指针，解析 32B/条 FieldInfo，取命中最多那槽。
再放一个技能，在动作期间读 m_skillModel，把范围类字段打出来。
"""
import os, sys, struct, time
sys.path.insert(0, os.getcwd())
import relaunch as R, nrtread as NR, il2obj, klass_index as KI

rd = NR.open_reader()
pid = int(R.pid())
if int(rd.pid()) != pid: rd.set_pid(pid)
u64 = lambda a: il2obj.u64(rd, a)
i32 = lambda a: il2obj.i32(rd, a)

def parse(p, n=160):
    out = []
    try: blk = rd.block_bin(p, 32 * n)
    except Exception: return out
    for i in range(0, len(blk) - 31, 32):
        name_p, type_p, par, off = struct.unpack_from("<QQQi", blk, i)
        if not (0x1000 < name_p < 0x800000000000): continue
        if not (0x1000 < type_p < 0x800000000000): continue
        if not (0 <= off < 0x8000): continue
        try: nm = il2obj.cstr(rd, name_p)
        except Exception: continue
        if not nm or len(nm) > 64: continue
        if not all(c.isalnum() or c in "_<>`.@[]" for c in nm): continue
        out.append((off, nm))
    return out

for cls in ("SkillModel", "KHColliderCom"):
    rec = (KI.recs(cls) or [{}])[0]
    klass = rec.get("klass")
    if not klass: print("\n[%s] no klass" % cls); continue
    head = rd.block_bin(klass, 0x240)
    best = (0, None, [])
    for off in range(0, 0x240, 8):
        p = struct.unpack_from("<Q", head, off)[0]
        if not (0x1000 < p < 0x800000000000): continue
        f = parse(p)
        if len(f) > best[0]: best = (len(f), off, f)
    print("\n=== %s klass=%#x 最佳 fields 槽 +%s -> %d 条 ===" %
          (cls, klass, ("0x%x" % best[1]) if best[1] is not None else "None", best[0]))
    KEY = [t for t in best[2] if any(k in t[1].lower() for k in
           ("search", "range", "area", "box", "aoe", "distance", "radius", "offset", "pos", "dir", "cd", "frame", "hurt", "attack"))]
    for off, nm in KEY[:40]:
        print("   +0x%04x %s" % (off, nm))
    if cls == "SkillModel":
        SM_FIELDS = best[2]

# 放技能并在动作期间读 skillModel
print("\n=== 放 skill1，动作期间读 m_skillModel ===")
import nrt_hold as H, action_mem as AM
from nrtnet import ActClient
act = ActClient(); H.press(act, 10); act.close()
t0 = time.time(); seen = set()
while time.time() - t0 < 3.0:
    st = AM.read()
    for tag in ("self", "opp"):
        for which in ("cur", "prev"):
            d = ((st.get(tag) or {}).get(which)) or {}
            p = d.get("ptr")
            if not p or p in seen: continue
            sm = u64(p + 0x78)
            if not (0x1000 < sm < 0x800000000000): continue
            try: cn = il2obj.kname(rd, sm)
            except Exception: cn = "?"
            if cn != "SkillModel": continue
            seen.add(p)
            print("\n %s.%s %s @%#x -> SkillModel %#x" % (tag, which, d.get("name"), p, sm))
            for off, nm in SM_FIELDS[:70]:
                print("   +0x%04x %-34s i32=%-12d q=%#x" % (off, nm, i32(sm+off), u64(sm+off)))
    time.sleep(0.1)
print("\n共拿到 %d 个不同动作的 SkillModel" % len(seen))
rd.close()
