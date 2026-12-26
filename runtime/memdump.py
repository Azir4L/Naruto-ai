"""memdump —— 用 nrthunt --watch 把一段内存按 int32 / float 双视图打印出来。

nrtmem 没部署，--watch 已经能做同样的事（一次可传任意多个地址，值是同一时刻读的）。
"""
import json
import struct
import subprocess
import sys

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
HUNT = "/data/local/tmp/nrthunt"


def sh(cmd, timeout=60):
    return subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % cmd],
                          capture_output=True, text=True, timeout=timeout).stdout


def pid():
    return sh("pidof com.tencent.KiHan").strip().split()[-1]


def dump_int32(base, n_words):
    """返回 [(off, int32, float_reinterpret)]"""
    addrs = [base + 4 * i for i in range(n_words)]
    args = ",".join("0x%x" % a for a in addrs)
    out = sh("%s --pid %s --i32 --watch %s --rounds 1 --interval 120" % (HUNT, pid(), args))
    rows = []
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("{"):
            vals = json.loads(ln)["v"]
            for i, v in enumerate(vals):
                iv = int(v)
                fv = struct.unpack("<f", struct.pack("<I", iv & 0xFFFFFFFF))[0]
                rows.append((4 * i, base + 4 * i, iv, fv))
            break
    return rows


def show(base, n_words, only_interesting=False):
    print("base=0x%x  %d words" % (base, n_words))
    print("%-8s %-18s %14s  %-14s" % ("off", "addr", "int32", "as float"))
    for off, addr, iv, fv in dump_int32(base, n_words):
        if only_interesting:
            ok = (0 <= iv <= 20000000) or (0.0 < fv < 1e6)
            if not ok:
                continue
        print("%-8d 0x%-16x %14d  %-14.6g" % (off, addr, iv, fv))


if __name__ == "__main__":
    base = int(sys.argv[1], 0)
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    show(base, n, only_interesting=("--all" not in sys.argv))
