# -*- coding: utf-8 -*-
"""在大窗口（默认 ±64KB）里找出所有「连续 flag==1 的 stride16 槽 run」，用于发现同构的
兄弟结构（例如对手坐标、相机坐标）。

用法（runtime/ 下）:
    py -u ../prog/run_finder.py <addr_hex> [radius] [--min-run 3] [--max-run 64]
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import mem_dd as MD  # noqa: E402

SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"


def ipid():
    import subprocess
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    a = int(sys.argv[1], 16)
    radius = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x10000
    minrun = int(sys.argv[sys.argv.index("--min-run") + 1]) if "--min-run" in sys.argv else 3
    maxrun = int(sys.argv[sys.argv.index("--max-run") + 1]) if "--max-run" in sys.argv else 64
    pid = ipid()
    start = (a - radius) & ~0xfff
    n = radius * 2
    print("[pid %d] scan 0x%x..0x%x (%.0f KB)" % (pid, start, start + n, n / 1024.0))
    b = MD.read(pid, start, n, gap=0.02)
    if not b or len(b) < n:
        print("[err] read %d/%d" % (len(b or b""), n))
        return
    runs = []
    cur = []
    for off in range(0, n - 15, 16):
        v, f = struct.unpack_from("<qq", b, off)
        if f == 1:
            cur.append((start + off, v / SC))
        else:
            if len(cur) >= minrun:
                runs.append(cur)
            cur = []
    if len(cur) >= minrun:
        runs.append(cur)
    print("[runs >=%d] %d" % (minrun, len(runs)))
    for r in runs:
        if len(r) > maxrun:
            print("  run %3d @0x%x  (too long, skipped)" % (len(r), r[0][0]))
            continue
        vals = " ".join("%.3f" % v for _, v in r)
        print("  run %3d @0x%x  %s" % (len(r), r[0][0], vals))


if __name__ == "__main__":
    main()
