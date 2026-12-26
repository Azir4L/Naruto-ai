# -*- coding: utf-8 -*-
"""多方向窗口差分扫描：每个方向前复位，按住期间读前后，报告每槽位移。

用法（runtime/ 下）:
    py -u ../prog/win_sweep.py --addr 0x7950c89f16e0 [--before 0x800] [--after 0x800]
                               [--dirs 0,1,2,3,4,5,6,7] [--sec 2.5] [--reset 1024,88]

输出：每个方向一行「动了哪些槽 → 位移多少」，以及跨方向汇总（哪些槽对哪个方向敏感）。
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"
DIRN = {0: "N", 1: "NE", 2: "E", 3: "SE", 4: "S", 5: "SW", 6: "W", 7: "NW"}


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def ipid():
    import subprocess
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def slots(pid, start, n):
    b = MD.read(pid, start, n, gap=0.0)
    if not b or len(b) < n:
        raise SystemExit("[err] read %d/%d" % (len(b or b""), n))
    out = {}
    for off in range(0, n - 15, 16):
        v, f = struct.unpack_from("<qq", b, off)
        if f == 1:
            out[start + off] = v / SC
    return out


def main():
    a = int(arg("--addr", "0", str), 16)
    before = int(arg("--before", "0x800", str), 0)
    after = int(arg("--after", "0x800", str), 0)
    dirs = [int(x) for x in arg("--dirs", "1,3,5,7").split(",")]
    sec = float(arg("--sec", "2.5", float))
    rx, ry = [int(v) for v in arg("--reset", "1024,88").split(",")]
    pid = ipid()
    start = (a - before) & ~0xf
    n = before + after
    print("[pid %d] window 0x%x..0x%x (%.1f KB)" % (pid, start, start + n, n / 1024.0))
    act = nrtnet.ActClient()
    act.send("reset")
    import subprocess
    sens = {}
    for d in dirs:
        # 复位
        for _ in range(2):
            subprocess.run([ADB, "-s", SER, "shell", "input", "tap", str(rx), str(ry)], timeout=20)
            time.sleep(0.6)
        time.sleep(1.6)
        A = slots(pid, start, n)
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.5)
        act.send("reset")
        B = slots(pid, start, n)
        common = sorted(set(A) & set(B))
        rows = sorted(((abs(B[k] - A[k]), k) for k in common), reverse=True)
        movers = [(k, B[k] - A[k]) for dd, k in rows if dd > 0.15]
        print("\n[dir %d %s] flag==1 %d->%d  movers=%d" % (d, DIRN.get(d, "?"), len(A), len(B), len(movers)))
        for k, dl in movers[:12]:
            print("   0x%x  delta=%+9.4f  (%12.6f -> %12.6f)" % (k, dl, A[k], B[k]))
            s = sens.setdefault(k, {})
            s[d] = dl
        if not movers:
            print("   (none)")
    print("\n==== 汇总：每槽对哪些方向敏感 ====")
    for k in sorted(sens):
        s = sens[k]
        print("  0x%x : %s" % (k, "  ".join("%s=%+8.4f" % (DIRN.get(d, d), v) for d, v in sorted(s.items()))))


if __name__ == "__main__":
    main()
