# -*- coding: utf-8 -*-
"""同一进程内对一小段窗口做「读 → 动作 → 读」差分，找随动作变化的 Q32.32 槽。

用法（runtime/ 下）:
    py -u ../prog/win_diff.py --addr 0x7950c89f16e0 [--before 0x800] [--after 0x800]
                              [--move 1 --sec 3] [--tap 1280 720] [--idle 2]

输出：窗口内所有 flag==1 的槽，Δ>0.3 的排前，带 before/after。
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
    mv = int(arg("--move", "-1", int))
    sec = float(arg("--sec", "3.0", float))
    tap = arg("--tap", None)
    idle = float(arg("--idle", "2.0", float))
    pid = ipid()
    start = (a - before) & ~0xf
    n = before + after
    print("[pid %d] window 0x%x..0x%x (%.1f KB)" % (pid, start, start + n, n / 1024.0))
    A = slots(pid, start, n)
    print("[A] %d flag==1 slots" % len(A))
    act = None
    if mv >= 0:
        act = nrtnet.ActClient()
        act.send("reset")
        act.send("move %d" % mv)
        print("[act] move %d hold %.1fs" % (mv, sec))
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.6)
        act.send("reset")
    elif tap:
        x, y = tap.split(",") if "," in tap else tap.split()
        import subprocess
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", x.strip(), y.strip()], timeout=20)
        print("[act] tap %s %s" % (x, y))
        time.sleep(idle)
    B = slots(pid, start, n)
    print("[B] %d flag==1 slots" % len(B))
    common = sorted(set(A) & set(B))
    rows = []
    for ad in common:
        rows.append((abs(B[ad] - A[ad]), ad, A[ad], B[ad]))
    rows.sort(reverse=True)
    print("\n== top movers (Δ>0.05) ==")
    shown = 0
    for d, ad, x0, x1 in rows:
        if d <= 0.05:
            break
        print("  0x%x  d=%8.4f  %12.6f -> %12.6f" % (ad, d, x0, x1))
        shown += 1
        if shown >= 40:
            print("  ... (truncated)")
            break
    if shown == 0:
        print("  (none)")
    print("\n== all in-arena slots (|v|<14) ==")
    for ad in sorted(common):
        v = B[ad]
        if abs(v) < 14:
            print("  0x%x  %12.6f%s" % (ad, v, "   <MOVED>" if abs(B[ad] - A[ad]) > 0.05 else ""))


if __name__ == "__main__":
    main()
