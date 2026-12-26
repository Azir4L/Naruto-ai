import sys, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import klass_index as KI

k, fl = KI.pick("ActorModel")
print("ActorModel klass=%s fields=%d" % (hex(k) if k else None, len(fl)))
pat = re.compile(r"pos|Pos|trans|Trans|rot|Rot|locat|Locat|move|Move|dir|Dir|offset|Offset|speed|Speed", re.I)
print("--- 命中的疑似位置/朝向/位移字段 ---")
for off, fn in fl:
    if pat.search(fn):
        print("   +%#06x %s" % (off, fn))
print()
for nm in ("PlayerModel", "KHStatusComponent", "BeHurtAction"):
    k2, f2 = KI.pick(nm)
    print("%s klass=%s fields=%d" % (nm, hex(k2) if k2 else None, len(f2)))
    for off, fn in f2:
        if pat.search(fn):
            print("   +%#06x %s" % (off, fn))
