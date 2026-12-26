import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import klass_index as KI
import il2obj as IO
import relaunch as R

print("pid", R.pid())
d = KI.load()
print("cache pid", d.get("pid"), "names", len(d.get("names") or {}), "alive", KI.alive())

for nm in ("HealthBar", "KHPositionComponent", "ActorModel", "PlayerModel", "KHPlayerVKeyComponent"):
    try:
        k, fl = KI.pick(nm)
        print("--- %s  klass=%s  fields=%d" % (nm, ("%#x" % k) if k else None, len(fl)))
        for off, fn in fl[:40]:
            print("     +%#06x %s" % (off, fn))
    except Exception as e:
        print("--- %s  ERR %s" % (nm, e))
