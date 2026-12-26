# -*- coding: utf-8 -*-
"""全内存按「9 连续 flag==1 槽」指纹找坐标结构（我方与对手应各有同一签名）。

用法（runtime/ 下）:
    py -u ../prog/sig_all.py [--min-run 9] [--budget 2700] [--out .cap/sig_all.json]
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)
import klass_rebase as KR  # noqa: E402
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
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    minrun = int(arg("--min-run", "9", int))
    budget = float(arg("--budget", "2700", float))
    out = arg("--out", os.path.join(HERE, "..", ".cap", "sig_all.json"))
    pid = ipid()
    segs = [(lo, hi) for lo, hi, perm, name in KR.maps_rows(pid)
            if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)]
    segs.sort()
    print("[pid %d] %d 段 / %.0f MB" % (pid, len(segs), sum(h - l for l, h in segs) / 1048576.0),
          flush=True)
    t0 = time.time()
    hits = []
    used = 0.0
    for si, (lo, hi) in enumerate(segs):
        if used > budget:
            print("[stop] budget", flush=True)
            break
        pos = lo
        while pos < hi:
            n = min(CH, hi - pos)
            b = MD.read(pid, pos, n, gap=0.0)
            got = len(b or b"")
            if got >= 64:
                arr = np.frombuffer(b[:got - got % 8], dtype="<i8")
                m = arr.size
                fl = arr[1:m:2] == 1
                if fl.any():
                    pad = np.concatenate(([False], fl, [False]))
                    d = np.diff(pad.astype(np.int8))
                    starts = np.nonzero(d == 1)[0]
                    ends = np.nonzero(d == -1)[0]
                    for s, e in zip(starts.tolist(), ends.tolist()):
                        L = e - s
                        if L < minrun:
                            continue
                        vals = (arr[2 * s:2 * s + 2 * L:2] / SC).tolist()
                        hits.append([pos + (2 * s) * 8, L, vals])
            pos += got if got > 0 else n
        used += (hi - lo) / 1048576.0
        if si % 25 == 0:
            print("  seg %d/%d used %.0fMB hits %d %.1fs"
                  % (si, len(segs), used, len(hits), time.time() - t0), flush=True)
    print("[done] hits %d  %.1fs" % (len(hits), time.time() - t0), flush=True)
    # 只保留长度 9~12 的
    keep = [h for h in hits if 9 <= h[1] <= 12]
    print("[keep len 9..12] %d" % len(keep))
    for ad, L, vals in keep:
        print("  @0x%x len=%2d  %s" % (ad, L, " ".join("%.3f" % v for v in vals)))
    json.dump({"pid": pid, "hits": [{"addr": hex(a), "len": L, "vals": v} for a, L, v in keep]},
              open(out, "w"), default=str)
    print("[saved] %s" % out)


if __name__ == "__main__":
    main()
