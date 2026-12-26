# -*- coding: utf-8 -*-
"""沿单一方向连续按 N 步，每步后读结构，观察是否饱和（撞墙）与饱和值。

用法（runtime/ 下）:
    py -u ../prog/walk_track.py --addr 0x7950c89f16e0 [--dir 2] [--steps 6] [--sec 2.0] [--n 9]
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
    return " ".join("  none  " if x is None else "%9.4f" % x for x in v)


def main():
    addr = int(arg("--addr", "0", str), 16)
    d = int(arg("--dir", "2", int))
    steps = int(arg("--steps", "6", int))
    sec = float(arg("--sec", "2.0", float))
    n = int(arg("--n", "9", int))
    pid = ipid()
    act = nrtnet.ActClient()
    act.send("reset")
    for _ in range(2):
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
        time.sleep(0.55)
    time.sleep(1.8)
    print("[pid %d] 0x%x dir=%d steps=%d sec=%.1f" % (pid, addr, d, steps, sec))
    print("  step 00  %s" % fmt(rd(pid, addr, n)))
    for i in range(steps):
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.45)
        act.send("reset")
        print("  step %02d  %s" % (i + 1, fmt(rd(pid, addr, n))))
    act.close()


if __name__ == "__main__":
    main()
