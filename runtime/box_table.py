# -*- coding: utf-8 -*-
"""★ 把 AnimationBoxData 全量落盘成 json（技能判定框真值表）。
   同时把 SkillModel 的 skillID/actionID 也落盘，便于后续关联。
   不追求归属，只保证「数据不丢」。
"""
import io, json, os, sys
sys.path.insert(0, os.getcwd())
import relaunch as R, klass_index as KI, il2obj, nrtread as NR

pid = int(R.pid())
rd = NR.open_reader()
if int(rd.pid()) != pid: rd.set_pid(pid)
Q = 4294967296.0
AF = dict((nm, off) for off, nm in KI.fields("AnimationBoxData"))
SF = dict((nm, off) for off, nm in KI.fields("SkillModel"))
TMP = os.environ.get("NRT_TMP", "/data/local/tmp/nrtclass")
OUT = os.path.join(os.getcwd(), "..", "models", "box_table.json")

def q64(a):
    v = il2obj.u64(rd, a)
    if v >= 1 << 63: v -= 1 << 64
    return round(v / Q, 4)

def vec3(a, base):
    o = AF[base]
    return [q64(a + o + 16 * k) for k in range(3)]

def enum(cls, limit):
    s = (R.su("%s --pid %d --class %s --top 5 --limit %d" % (TMP, pid, cls, limit), timeout=360).stdout) or ""
    o = []
    for ln in s.splitlines():
        if "obj=" in ln:
            try: o.append(int(ln.split("obj=")[1].strip(), 16))
            except Exception: pass
    return o

boxes = enum("AnimationBoxData", 200)
print("box 实例 %d" % len(boxes))
recs = []
for a in boxes:
    try:
        r = {"addr": a, "boxMask": il2obj.i32(rd, a + AF["boxMask"])}
        for base in ("attack_pos", "attack_size", "weapon_pos", "weapon_size",
                     "hurt_pos0", "hurt_size0", "hurt_pos1", "hurt_size1",
                     "hurt_pos2", "hurt_size2"):
            r[base] = vec3(a, base)
        r["_nonempty"] = any(abs(v) > 1e-6 for k in ("attack_pos", "attack_size", "hurt_pos0", "hurt_size0")
                             for v in r[k])
        recs.append(r)
    except Exception:
        pass

skills = enum("SkillModel", 64)
srecs = []
for a in skills:
    try:
        srecs.append({"addr": a,
                      "skillID": il2obj.i32(rd, a + SF["skillID_checksum_replace"]),
                      "actionID": il2obj.i32(rd, a + SF["actionID_checksum_replace"])})
    except Exception:
        pass

io.open(OUT, "w", encoding="utf-8").write(json.dumps(
    {"pid": pid, "q": Q, "boxes": recs, "skills": srecs}, ensure_ascii=False, indent=1))
nz = sum(1 for r in recs if r["_nonempty"])
print("写出 %s  boxes %d（非空 %d）  skills %d" % (OUT, len(recs), nz, len(srecs)))
uniq = {}
for r in recs:
    if not r["_nonempty"]: continue
    k = (tuple(r["attack_pos"]), tuple(r["attack_size"]))
    uniq[k] = uniq.get(k, 0) + 1
print("\n非空攻击框去重后 %d 种：" % len(uniq))
for k, n in sorted(uniq.items(), key=lambda kv: -kv[1]):
    print("   pos=%-26s size=%-26s  x%d" % (k[0], k[1], n))
rd.close()
