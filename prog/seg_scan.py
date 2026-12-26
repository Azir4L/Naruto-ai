# -*- coding: utf-8 -*-
"""单段 Q32.32 三元组扫描 + 前后差分（用于只扫 ~200MB 的小范围，快速定位对手坐标）。

用法（runtime/ 下）:
    py -u ../prog/seg_scan.py --addr 0x7950c89f16e0 --do "enemy"   # 以 addr 所在段为扫描范围
    py -u ../prog/seg_scan.py --lo 0x7950bcc00000 --hi 0x7950c8ec1000 --do "enemy"

--do 支持:
    enemy    : 调 panel.summon_enemy()（把对手传送到自机身上）
    move:N   : nrtact move N 保持 --sec 秒
    reset    : 点 HUD_RESET 两次
    idle     : 什么都不做（对照组）
"""
import json
import os
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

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


def scan(pid, lo, hi, ax=14.0, ay=4.0, az=14.0):
    """返回 {addr: (x,y,z)}，addr 为三元组第一槽（x）的地址。"""
    out = {}
    pos = lo
    t0 = time.time()
    while pos < hi:
        n = min(CH, hi - pos)
        b = MD.read(pid, pos, n, gap=0.0)
        got = len(b or b"")
        if got >= 64:
            a = np.frombuffer(b[:got - got % 8], dtype="<i8")
            m = a.size
            if m > 12:
                # 布局：int64 偶数索引 = Q32.32 值，奇数索引 = flag
                fl = a[1:m - 10:2] == 1          # fl[j] 对应 x 的 flag，int64 索引 i = 1 + 2j
                cond = fl[:-4] & fl[2:-2] & fl[4:]
                hit = np.nonzero(cond)[0] * 2 + 1
                for i in hit:
                    if a[i - 1] == 1:
                        continue
                    x = a[i - 1] / SC
                    y = a[i + 1] / SC
                    z = a[i + 3] / SC
                    if abs(x) > ax or abs(y) > ay or abs(z) > az:
                        continue
                    if abs(x) < 1e-6 and abs(z) < 1e-6:
                        continue
                    out[pos + i * 8] = (x, y, z)
        pos += got if got > 0 else n
    print("  [scan] 0x%x..0x%x %.1f MB -> %d pts (%.1fs)" % (lo, hi, (hi - lo) / 1048576.0,
                                                            len(out), time.time() - t0))
    return out


def do_action(kind, sec):
    act = None
    if kind.startswith("move:"):
        d = int(kind.split(":")[1])
        act = nrtnet.ActClient()
        act.send("reset")
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.5)
        act.send("reset")
        act.close()
    elif kind == "enemy":
        os.chdir(RT)
        import panel
        print("  [act] summon_enemy")
        panel.summon_enemy()
        time.sleep(2.4)
    elif kind == "reset":
        for _ in range(2):
            subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
            time.sleep(0.55)
        time.sleep(1.6)
    elif kind == "idle":
        time.sleep(sec)
    else:
        raise SystemExit("unknown --do %s" % kind)


def main():
    a = arg("--addr", None)
    if a:
        lo, hi = None, None
        import klass_rebase as K
        t = int(a, 16)
        for r in K.maps_rows(ipid()):
            if r[0] <= t < r[1]:
                lo, hi = r[0], r[1]
                print("[seg] 0x%x-0x%x %.1f MB %r" % (lo, hi, (hi - lo) / 1048576.0, r[3]))
                break
        if lo is None:
            raise SystemExit("addr not in maps")
    else:
        lo = int(arg("--lo", "0", str), 0)
        hi = int(arg("--hi", "0", str), 0)
    kind = arg("--do", "idle")
    sec = float(arg("--sec", "2.5", float))
    pid = ipid()
    print("[pid %d]" % pid)
    A = scan(pid, lo, hi)
    do_action(kind, sec)
    B = scan(pid, lo, hi)
    common = set(A) & set(B)
    print("[common] %d" % len(common))
    rows = []
    for ad in common:
        d = ((B[ad][0] - A[ad][0]) ** 2 + (B[ad][2] - A[ad][2]) ** 2) ** 0.5
        if d > 0.25:
            rows.append((d, ad, A[ad], B[ad]))
    rows.sort(reverse=True)
    print("[moved>0.25] %d" % len(rows))
    for d, ad, p0, p1 in rows[:40]:
        print("  0x%x  d=%7.3f  (%.3f,%.3f,%.3f) -> (%.3f,%.3f,%.3f)" % (ad, d, p0[0], p0[1], p0[2],
                                                                         p1[0], p1[1], p1[2]))
    if len(rows) > 40:
        print("  ... %d more" % (len(rows) - 40))
    json.dump({"a": {hex(k): v for k, v in A.items()}, "b": {hex(k): v for k, v in B.items()}},
              open(os.path.join(HERE, "..", ".cap", "seg_%s.json" % kind.replace(":", "_")), "w"))
    print("[saved] .cap/seg_%s.json" % kind.replace(":", "_"))


if __name__ == "__main__":
    main()
