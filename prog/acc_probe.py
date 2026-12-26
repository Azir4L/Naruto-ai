# -*- coding: utf-8 -*-
"""沿同一方向连续走 N 段，做多点时序采样，判断地址是否「累计跟随」。

判据（比「走回去」稳）：
    真正的角色坐标在连续同向走位时应当累积变化，且每段增量符号一致、
    量级相近（速度 × 时间）。静态配置 / 动画常量不累积。

用法（runtime/ 下）:
    py -u ../prog/acc_probe.py <pid> --file .cap/qs_tri.json --dir 2 --n 3 --sec 2.5
    py -u ../prog/acc_probe.py <pid> --addrs 0x7950c89f1820,0x7950c89f1740 --dir 2
"""
import json
import os
import struct
import subprocess
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"
SC = float(1 << 32)
CAP = os.path.join(ROOT, ".cap")


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return type(d)(sys.argv[i + 1])
    return d


def sh(cmd, t=60):
    r = subprocess.run([ADB, "-s", SER, "shell", cmd], capture_output=True, timeout=t)
    return (r.stdout or b"").decode("utf-8", "replace")


def grab():
    p = os.path.join(CAP, "_acc.png")
    sh("screencap -p /data/local/tmp/_acc.png")
    subprocess.run([ADB, "-s", SER, "pull", "/data/local/tmp/_acc.png", p],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(p).convert("L"), dtype=np.float32)


def rd(pid, a):
    b = MD.read(pid, a, 48, gap=0.0)
    if not b or len(b) < 48:
        return None
    q = struct.unpack_from("<6q", b, 0)
    return (q[0] / SC, q[2] / SC, q[4] / SC, int(q[1]), int(q[3]), int(q[5]))


def main():
    pid = int(sys.argv[1])
    if "--addrs" in sys.argv:
        addrs = [int(x, 16) for x in arg("--addrs", "").split(",") if x.strip()]
    else:
        j = json.load(open(os.path.join(ROOT, arg("--file", ".cap/qs_tri.json")), encoding="utf-8"))
        addrs = [int(h["addr"], 16) - 8 for h in j["hits"]]
    if not addrs:
        print("[err] 无地址（qs_tri.json 的 hits 可能为空，改用 --addrs）")
        return
    d = arg("--dir", 2)
    n = arg("--n", 3)
    sec = arg("--sec", 2.5)
    print("[pid] %d  %d 地址  dir=%d  n=%d  sec=%.1f" % (pid, len(addrs), d, n, sec), flush=True)

    seq = {a: [] for a in addrs}
    fds = []
    prev = grab()
    for k in range(n + 1):
        for a in addrs:
            v = rd(pid, a)
            if v:
                seq[a].append(v[:3])
        if k == n:
            break
        act = nrtnet.ActClient()
        act.send("reset")
        time.sleep(0.3)
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        act.close()
        time.sleep(0.6)
        cur = grab()
        fds.append(float(np.abs(prev[::4, ::4] - cur[::4, ::4]).mean()))
        prev = cur
        print("  [walk %d] dir=%d %.1fs  帧差 %.2f" % (k + 1, d, sec, fds[-1]), flush=True)

    print("\n=== 时序（每段增量 dxz）===")
    for a in addrs:
        s = seq[a]
        if len(s) < 2:
            print("  0x%x 读取不足" % a)
            continue
        incs = []
        for i in range(1, len(s)):
            dx = s[i][0] - s[i - 1][0]
            dz = s[i][2] - s[i - 1][2]
            incs.append((dx, dz, (dx * dx + dz * dz) ** 0.5, dx + dz))
        acc = sum(abs(x[3]) for x in incs)
        same = all((x[3] > 0) == (incs[0][3] > 0) for x in incs) if incs else False
        print("  0x%x  累计|Δ|=%.3f  同号=%s" % (a, acc, same))
        for i, (dx, dz, dl, ds) in enumerate(incs):
            print("      seg%d  dx=%+.3f dz=%+.3f |d|=%.3f" % (i + 1, dx, dz, dl))
        print("      seq %s" % (["(%.2f,%.2f,%.2f)" % t for t in s]))


if __name__ == "__main__":
    main()
