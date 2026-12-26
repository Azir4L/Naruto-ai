# -*- coding: utf-8 -*-
"""在指定地址附近扫出所有「Q32.32 stride16 且 flag==1」的槽，按值打印，帮助看清结构。

用法（runtime/ 下）:
    py -u ../prog/q32_window.py <addr_hex> [before] [after] [--min -40] [--max 40]
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import mem_dd as MD  # noqa: E402

SC = float(1 << 32)


def ipid():
    import subprocess
    r = subprocess.run(["D:/leidian/LDPlayer14/adb.exe", "-s", "emulator-5554",
                        "shell", "pidof com.tencent.KiHan"], capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    a = int(sys.argv[1], 16)
    before = int(sys.argv[2], 0) if len(sys.argv) > 2 and not sys.argv[2].startswith("-") else 256
    after = int(sys.argv[3], 0) if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else 1024
    lo, hi = -40.0, 40.0
    if "--min" in sys.argv:
        lo = float(sys.argv[sys.argv.index("--min") + 1])
    if "--max" in sys.argv:
        hi = float(sys.argv[sys.argv.index("--max") + 1])
    pid = ipid()
    start = (a - before) & ~0xf
    n = before + after
    b = MD.read(pid, start, n, gap=0.0)
    if not b or len(b) < n:
        print("[err] read failed %d/%d" % (len(b or b""), n))
        return
    print("[pid %d] window 0x%x..0x%x" % (pid, start, start + n))
    run = []
    for off in range(0, n - 15, 16):
        v, f = struct.unpack_from("<qq", b, off)
        if f == 1:
            val = v / SC
            ok = lo < val < hi
            run.append((start + off, val, ok))
        else:
            if run:
                print_run(run)
                run = []
    if run:
        print_run(run)
    total = sum(1 for off in range(0, n - 15, 16)
                if struct.unpack_from("<q", b, off + 8)[0] == 1)
    print("[slots with flag==1] %d / %d" % (total, n // 16))


def print_run(run):
    print("--- run %d slots @0x%x" % (len(run), run[0][0]))
    for i, (addr, val, ok) in enumerate(run):
        print("   [%2d] 0x%x  %12.5f %s" % (i, addr, val, "" if ok else "(out)"))


if __name__ == "__main__":
    main()
