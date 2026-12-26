# -*- coding: utf-8 -*-
"""对一个已知的 Q32.32 结构做「复位 → 各方向走 → 读数」的语义标定。

用法（runtime/ 下）:
    py -u ../prog/axis_probe.py --addr 0x7950c89f16e0 [--n 9] [--sec 2.5]

输出：复位后的基线值、每个方向的读数、以及推算出的「哪个槽是哪个轴 / 正负号」。
"""
import os
import struct
import subprocess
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
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def rd(pid, addr, n):
    b = MD.read(pid, addr, n * 16, gap=0.0)
    out = []
    for k in range(n):
        v, f = struct.unpack_from("<qq", b, k * 16)
        out.append(v / SC if f == 1 else None)
    return out


def fmt(v):
    return "  ".join("  none  " if x is None else "%9.4f" % x for x in v)


def main():
    addr = int(arg("--addr", "0", str), 16)
    n = int(arg("--n", "9", int))
    sec = float(arg("--sec", "2.5", float))
    pid = ipid()
    act = nrtnet.ActClient()
    act.send("reset")

    def reset():
        for _ in range(2):
            subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
            time.sleep(0.55)
        time.sleep(1.8)

    reset()
    base = rd(pid, addr, n)
    print("[pid %d] 0x%x  n=%d" % (pid, addr, n))
    print("  base : %s" % fmt(base))
    res = []
    for d in (0, 2, 4, 6):
        reset()
        r0 = rd(pid, addr, n)
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.5)
        act.send("reset")
        r1 = rd(pid, addr, n)
        delta = [None if (a is None or b is None) else b - a for a, b in zip(r0, r1)]
        big = max((abs(x) for x in delta if x is not None), default=0.0)
        print("  %-2s   d=%s   |max|=%.4f" % (DIRN[d], "  ".join(" none " if x is None else "%+8.4f" % x for x in delta), big))
        res.append((d, delta, r0, r1))
    print("\n== 逐槽方向敏感度 ==")
    for k in range(n):
        row = []
        for d, delta, _, _ in res:
            v = delta[k]
            if v is not None and abs(v) > 0.2:
                row.append("%s=%+.3f" % (DIRN[d], v))
        if row:
            print("  slot %2d @0x%x : %s" % (k, addr + k * 16, "  ".join(row)))
    reset()
    print("\n  reset: %s" % fmt(rd(pid, addr, n)))


if __name__ == "__main__":
    main()
