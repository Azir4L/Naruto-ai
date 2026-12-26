# -*- coding: utf-8 -*-
"""按住走位期间连续采样地址值（不是「走完再读」），用来找真正跟随角色的坐标。

为什么必须「按住期间采样」：
    上一轮 acc_probe 每段走完才读一次，而实测那三次走位帧差只有 1.1~1.4
    （= 根本没动，角色贴在场边），于是所有地址「Δ=0」——这是假阴性。
    真正的走位必须在按住键的过程中就采样，且先用帧差确认「真的在走」。

流程：
    1. adb input tap HUD_RESET 两次 → 双方回出生点
    2. 依次试 dir 0/2/4/6，各按 0.8s，帧差最大者 = 当前可走方向
    3. 按住该方向 4.0s，期间每 0.35s 读一遍全部地址 → 时间序列
    4. 输出累计位移、单调性、帧差

用法（runtime/ 下）:
    py -u ../prog/walk_probe.py <pid> --file .cap/qs_tri.json --sec 4.0
    py -u ../prog/walk_probe.py <pid> --addrs 0x..,0x.. --sec 4.0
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
HUD_RESET = (1024, 88)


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
    p = os.path.join(CAP, "_wp.png")
    sh("screencap -p /data/local/tmp/_wp.png")
    subprocess.run([ADB, "-s", SER, "pull", "/data/local/tmp/_wp.png", p],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(p).convert("L"), dtype=np.float32)


def fdiff(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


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
        addrs = [int(h["addr"], 16) for h in j.get("hits", [])]
        if not addrs:
            # hits 为空时退而用 qsA 的站立带候选
            q = json.load(open(os.path.join(ROOT, ".cap", "qsA.json"), encoding="utf-8"))
            addrs = [int(p[0]) - 8 for p in q["pts"][:60]]
    if not addrs:
        print("[err] 无地址")
        return
    sec = arg("--sec", 4.0)
    step = arg("--step", 0.35)
    print("[pid] %d  %d 地址" % (pid, len(addrs)), flush=True)

    sh("input tap %d %d" % HUD_RESET)
    time.sleep(0.5)
    sh("input tap %d %d" % HUD_RESET)
    time.sleep(2.0)

    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.4)

    print("[探测方向]", flush=True)
    base = grab()
    best, bestv = None, 0.0
    for d in (0, 2, 4, 6, 1, 3, 5, 7):
        act.send("move %d" % d)
        time.sleep(0.8)
        cur = grab()
        v = fdiff(base, cur)
        act.send("move 8")
        time.sleep(0.45)
        act.send("reset")
        time.sleep(0.25)
        base = cur
        print("   dir %d  帧差 %.2f" % (d, v), flush=True)
        if v > bestv:
            best, bestv = d, v
    if best is None or bestv < 12.0:
        print("[abort] 没有可走方向（best=%s %.2f）" % (best, bestv), flush=True)
        act.close()
        return
    print("[dir] %d 帧差 %.2f —— 开始按住采样" % (best, bestv), flush=True)

    act.send("reset")
    time.sleep(0.3)
    act.send("move %d" % best)

    t0 = time.time()
    series = {a: [] for a in addrs}
    frames = []
    prev = grab()
    while time.time() - t0 < sec:
        for a in addrs:
            v = rd(pid, a)
            if v:
                series[a].append(v[:3])
        now = grab()
        frames.append(fdiff(prev, now))
        prev = now
        time.sleep(step)
    act.send("move 8")
    time.sleep(0.4)
    act.send("reset")
    act.close()

    print("[按住期间帧差] min %.2f / max %.2f" % (min(frames), max(frames)), flush=True)

    rows = []
    for a in addrs:
        s = series[a]
        if len(s) < 3:
            continue
        dx = s[-1][0] - s[0][0]
        dz = s[-1][2] - s[0][2]
        dl = (dx * dx + dz * dz) ** 0.5
        # 单调性：x/z 各自逐段增量同号的比例
        mono = 0
        tot = 0
        for i in range(1, len(s)):
            for k in (0, 2):
                dd = s[i][k] - s[i - 1][k]
                if abs(dd) > 1e-4:
                    tot += 1
                    if abs(dd) > 0:
                        mono += 1
        rows.append((dl, a, s[0], s[-1], len(s)))
    rows.sort(reverse=True)
    print("\n=== 按住期间累计位移 top ===", flush=True)
    for dl, a, a0, a1, n in rows[:30]:
        print("  0x%x  |d|=%.3f  n=%d  (%.2f,%.2f,%.2f) -> (%.2f,%.2f,%.2f)"
              % (a, dl, n, a0[0], a0[1], a0[2], a1[0], a1[1], a1[2]), flush=True)
    json.dump({"pid": pid, "dir": best, "sec": sec,
               "rows": [{"addr": "0x%x" % a, "d": dl, "a": a0, "b": a1} for dl, a, a0, a1, n in rows]},
              open(os.path.join(CAP, "walk_probe.json"), "w", encoding="utf-8"), indent=0)
    print("[done] -> .cap/walk_probe.json", flush=True)


if __name__ == "__main__":
    main()
