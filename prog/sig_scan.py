# -*- coding: utf-8 -*-
"""在一段内存里找出所有「连续 flag==1 的 stride16 槽 run」，并打印 run 内数值。
用于找同构兄弟结构（例如对手坐标 / 相机）。

用法（runtime/ 下）:
    py -u ../prog/sig_scan.py --addr 0x7950c89f16e0 [--min-run 3] [--max-run 16]
    py -u ../prog/sig_scan.py --lo 0x... --hi 0x... [--min-run 3]
"""
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)
import mem_dd as MD  # noqa: E402

SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"
CH = 8 << 20


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def ipid():
    import subprocess
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    a = arg("--addr", None)
    pid = ipid()
    if a:
        import klass_rebase as K
        t = int(a, 16)
        lo = hi = None
        for r in K.maps_rows(pid):
            if r[0] <= t < r[1]:
                lo, hi = r[0], r[1]
                print("[seg] 0x%x-0x%x %.1f MB %r" % (lo, hi, (hi - lo) / 1048576.0, r[3]))
                break
        if lo is None:
            raise SystemExit("addr not in maps")
    else:
        lo = int(arg("--lo", "0", str), 0)
        hi = int(arg("--hi", "0", str), 0)
    minrun = int(arg("--min-run", "3", int))
    maxrun = int(arg("--max-run", "16", int))
    print("[pid %d] scan %.1f MB" % (pid, (hi - lo) / 1048576.0), flush=True)
    runs = []
    t0 = time.time()
    pos = lo
    while pos < hi:
        n = min(CH, hi - pos)
        b = MD.read(pid, pos, n, gap=0.0)
        got = len(b or b"")
        if got >= 32:
            arr = np.frombuffer(b[:got - got % 8], dtype="<i8")
            m = arr.size
            fl = arr[1:m:2] == 1          # fl[j] = flag of slot j
            if fl.any():
                # 找连续 True 段
                pad = np.concatenate(([False], fl, [False]))
                d = np.diff(pad.astype(np.int8))
                starts = np.nonzero(d == 1)[0]
                ends = np.nonzero(d == -1)[0]
                for s, e in zip(starts.tolist(), ends.tolist()):
                    L = e - s
                    if L < minrun:
                        continue
                    vals = arr[2 * s:2 * s + 2 * L:2] / SC
                    runs.append((pos + (1 + 2 * s) * 8, L, vals.tolist()))
        pos += got if got > 0 else n
    print("[runs] %d  (%.1fs)" % (len(runs), time.time() - t0))
    shown = 0
    for ad, L, vals in runs:
        if L > maxrun:
            continue
        print("  @0x%x len=%2d  %s" % (ad, L, " ".join("%.3f" % v for v in vals)))
        shown += 1
        if shown >= 200:
            print("  ... (truncated at 200)")
            break


if __name__ == "__main__":
    main()
