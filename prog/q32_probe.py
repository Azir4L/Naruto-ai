# -*- coding: utf-8 -*-
"""对一批 Q32.32 三元组地址做「读 → 走 → 读」差分，判断哪些真的跟随角色移动。

地址约定（与 qs_scan.py 输出一致）：qs 里存的是 **flag 地址**，值本体在其 -8。
一个三元组 = 值@base、flag@base+8、值@base+16、flag@base+24、值@base+32、flag@base+40。

用法:
    cd runtime
    py -u ../prog/q32_probe.py --file ../../.cap/qsA.json --y0 -3.8 --y1 -2.0 --ax 12 --az 8 [dir] [sec]
    py -u ../prog/q32_probe.py --addrs 0x7951c4be6310,0x... [dir] [sec]
"""
import json
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

ADB = MD.ADB
S = "emulator-5554"
SC = float(1 << 32)


def getpid():
    r = subprocess.run([ADB, "-s", S, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return d


def read_triple(pid, a):
    """a = 三元组起始(值)地址"""
    b = MD.read(pid, a, 48, gap=0.0)
    if not b or len(b) < 48:
        return None
    q = struct.unpack_from("<6q", b, 0)
    return (q[0] / SC, q[2] / SC, q[4] / SC, q[1], q[3], q[5])


def main():
    pid = getpid()
    if "--addrs" in sys.argv:
        addrs = [int(x, 16) for x in arg("--addrs", "").split(",") if x.strip()]
        rest = []
    else:
        j = json.load(open(arg("--file", ""), encoding="utf-8"))
        y0, y1 = float(arg("--y0", -3.8)), float(arg("--y1", -2.0))
        ax, az = float(arg("--ax", 12.0)), float(arg("--az", 8.0))
        addrs = [int(p[0]) - 8 for p in j["pts"]
                 if y0 < p[2] < y1 and abs(p[1]) < ax and abs(p[3]) < az]
        rest = []
    if not addrs:
        print("[err] 没有地址")
        return
    d = int(arg("--dir", "6"))
    sec = float(arg("--sec", "2.5"))
    print("[pid] %d  地址 %d 个  dir=%d %.1fs" % (pid, len(addrs), d, sec))

    before = {}
    for a in addrs:
        v = read_triple(pid, a)
        if v:
            before[a] = v
    print("[read A] %d/%d" % (len(before), len(addrs)))

    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.3)
    act.send("move %d" % d)
    time.sleep(sec)
    act.send("move 8")
    time.sleep(0.8)
    act.send("reset")
    act.close()

    rows = []
    for a, p in before.items():
        q = read_triple(pid, a)
        if not q:
            continue
        dx, dz = q[0] - p[0], q[2] - p[2]
        dd = (dx * dx + dz * dz) ** 0.5
        rows.append((dd, a, p, q))
    rows.sort(reverse=True)
    print("=== 位移 top 25 ===")
    for dd, a, p, q in rows[:25]:
        print("  0x%x  dxz=%.4f  (%.3f,%.3f,%.3f)[f=%d%d%d] -> (%.3f,%.3f,%.3f)"
              % (a, dd, p[0], p[1], p[2], p[3], p[4], p[5], q[0], q[1], q[2]))
    json.dump([{"addr": "0x%x" % a, "dxz": dd, "a": p, "b": q} for dd, a, p, q in rows],
              open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap",
                                "q32_probe.json"), "w", encoding="utf-8"), indent=0)


if __name__ == "__main__":
    main()
