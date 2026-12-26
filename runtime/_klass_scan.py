import struct, time, json, os, relaunch as R, nrtread as NR
rd = NR.open_reader(); pid=int(R.pid())
if int(rd.pid())!=pid: rd.set_pid(pid)
SELFTAG = 0x40
LO, HI = 0x78ad20000000, 0x78ad2d000000
CHUNK = 224*1024
OV = 0x100
def u64(a):
    try: return struct.unpack_from("<Q", rd.block_bin(a,8),0)[0]
    except Exception: return 0
def cstr(s,m=48):
    if s < 0x1000: return None
    try: b=rd.block_bin(s,m)
    except Exception: return None
    z=b.find(b"\x00")
    if z <= 0: return None
    return b[:z].decode("utf-8","replace")
print("verify known klass 0x78ad20d03740:")
K=0x78ad20d03740
print("  name=", cstr(u64(K+0x10)), " ns=", cstr(u64(K+0x18)), " self40=%#x self48=%#x" % (u64(K+0x40), u64(K+0x48)))
found={}
t0=time.time(); n=0
a = LO
while a < HI:
    n += 1
    ln = min(CHUNK, HI-a)
    try: b = rd.block_bin(a, ln)
    except Exception:
        a += ln - OV; continue
    base = a
    for i in range(0, ln-8, 8):
        v = struct.unpack_from("<Q", b, i)[0]
        if v == 0: continue
        addr = base + i
        if v != addr - SELFTAG: continue
        K = addr - SELFTAG
        if K < LO: continue
        if u64(K+0x48) != K: continue
        nm = cstr(u64(K+0x10))
        if nm: found.setdefault(nm, []).append(K)
    a += ln - OV
print("scan %.1fs chunks=%d names=%d" % (time.time()-t0, n, len(found)))
hb = found.get("HealthBar", [])
print("HealthBar klasses:", [hex(x) for x in hb])
allk = [ (nm, ks) for nm,ks in found.items() ]
print("sample names:", list(found.keys())[:25])
print("KHPlayerActor:", [hex(x) for x in found.get("KHPlayerActor",[])])
print("KHStatusComponent:", [hex(x) for x in found.get("KHStatusComponent",[])])
json.dump({nm:[hex(k) for k in ks] for nm,ks in found.items()}, open("../models/klasses.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved != models/klasses.json  names=%d" % len(found))
rd.close()
