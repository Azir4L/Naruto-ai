"""测「读量/节奏 vs 游戏被杀」的关系。

用法：py -u _dbg_readload.py <MB总数> <块MB> <块间sleep秒>
"""
import subprocess, sys, time

ADB = "D:/leidian/LDPlayer14/adb.exe"
PKG = "com.tencent.KiHan"


def pid():
    r = subprocess.run([ADB, "shell", "pidof " + PKG], capture_output=True, timeout=60)
    s = r.stdout.decode("utf-8", "replace").strip()
    return s.split()[0] if s else None


def sh(c, to=300):
    r = subprocess.run([ADB, "shell", c], capture_output=True, timeout=to)
    return r.stdout.decode("utf-8", "replace")


total_mb = int(sys.argv[1]) if len(sys.argv) > 1 else 400
chunk_mb = int(sys.argv[2]) if len(sys.argv) > 2 else 64
pause = float(sys.argv[3]) if len(sys.argv) > 3 else 0.15

P = pid()
print("[t] pid", P, "total %dMB chunk %dMB pause %.2fs" % (total_mb, chunk_mb, pause))
if not P:
    sys.exit("no game")

# 找一块够大的匿名 rw 段当读源（不碰游戏关键区也不重要，只看读量影响）
maps = sh("cat /proc/%d/maps" % int(P))
segs = []
for ln in maps.splitlines():
    parts = ln.split()
    if len(parts) < 2:
        continue
    if "rw" not in parts[1]:
        continue
    if len(parts) > 5 and parts[5].startswith("["):
        continue
    try:
        lo, hi = parts[0].split("-")
        segs.append((int(lo, 16), int(hi, 16)))
    except Exception:
        pass
segs.sort(key=lambda s: -(s[1] - s[0]))
print("[t] big segs:", [("%#x" % a, "%.0fMB" % ((b - a) / 1048576.0)) for a, b in segs[:3]])
lo, hi = segs[0]

done = 0
t0 = time.time()
addr = lo
while done < total_mb * 1048576 and addr < hi:
    n = min(chunk_mb * 1048576, hi - addr)
    out = sh("toybox dd if=/proc/%d/mem bs=1048576 count=%d skip=%d 2>/dev/null | wc -c"
             % (int(P), n // 1048576, addr // 1048576), to=600)
    done += n
    addr += n
    print("[t]  %5.0fMB  %s  alive=%s" % (done / 1048576.0, out.strip(), pid()))
    if pid() != P:
        print("[t] KILLED after %.0fMB / %.1fs" % (done / 1048576.0, time.time() - t0))
        break
    if pause:
        time.sleep(pause)
print("[t] end pid", pid(), "final %s" % ("ALIVE" if pid() == P else "DEAD"))
