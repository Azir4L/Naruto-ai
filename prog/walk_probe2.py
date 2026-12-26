# -*- coding: utf-8 -*-
"""按住走位「期间」连续采样：先复位到出生点，再边按边读，逐段验帧差。

与 walk_probe.py 的区别：
  - 每次采样前先点游戏内「复位」（HUD_RESET）把双方送回出生点，避免贴墙
  - 采样循环里同时抓帧，每段都记录帧差；只有帧差 > 12 的段才算「真在走」
  - 可以一次跑多个方向，每个方向单独复位

用法（runtime/ 下）:
    py -u ../prog/walk_probe2.py <pid> --addrs 0x..,0x.. --dirs 6,2,1,3 --sec 3.0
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
import nrtnet as NN  # noqa: E402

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


def grab(tag="_wp2"):
    p = os.path.join(CAP, tag + ".png")
    sh("screencap -p /data/local/tmp/_w2.png")
    subprocess.run([ADB, "-s", SER, "pull", "/data/local/tmp/_w2.png", p],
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


def reset_pos():
    sh("input tap %d %d" % HUD_RESET)
    time.sleep(0.6)
    sh("input tap %d %d" % HUD_RESET)
    time.sleep(2.2)


def main():
    pid = int(sys.argv[1])
    addrs = [int(x, 16) for x in arg("--addrs", "").split(",") if x.strip()]
    if not addrs:
        print("[err] 需要 --addrs")
        return
    dirs = [int(x) for x in arg("--dirs", "6,2,1,3").split(",") if x.strip()]
    sec = arg("--sec", 3.0)
    step = arg("--step", 0.3)
    print("[pid] %d  %d 地址  dirs=%s  sec=%.1f" % (pid, len(addrs), dirs, sec), flush=True)

    act = NN.ActClient()
    out = {}
    for d in dirs:
        reset_pos()
        act.send("reset")
        time.sleep(0.3)
        before = {a: rd(pid, a) for a in addrs}
        act.send("move %d" % d)
        t0 = time.time()
        series = {a: [] for a in addrs}
        fds = []
        prev = grab()
        while time.time() - t0 < sec:
            for a in addrs:
                v = rd(pid, a)
                if v:
                    series[a].append(v[:3])
            cur = grab()
            fds.append(fdiff(prev, cur))
            prev = cur
            time.sleep(step)
        act.send("move 8")
        time.sleep(0.5)
        act.send("reset")
        time.sleep(0.3)

        moving = max(fds) > 12.0
        print("\n[dir %d] 帧差 max=%.2f avg=%.2f  %s"
              % (d, max(fds), sum(fds) / len(fds), "真在走" if moving else "没走-忽略"), flush=True)
        rows = []
        for a in addrs:
            s = series[a]
            if len(s) < 2:
                continue
            dx = s[-1][0] - s[0][0]
            dz = s[-1][2] - s[0][2]
            dl = (dx * dx + dz * dz) ** 0.5
            rows.append((dl, a, s[0], s[-1], len(s)))
        rows.sort(reverse=True)
        for dl, a, a0, a1, n in rows:
            print("   0x%x  |d|=%.3f n=%d  (%.2f,%.2f,%.2f) -> (%.2f,%.2f,%.2f)"
                  % (a, dl, n, a0[0], a0[1], a0[2], a1[0], a1[1], a1[2]), flush=True)
        out["dir%d" % d] = {"moving": moving, "fds": fds,
                            "rows": [{"addr": "0x%x" % a, "d": dl, "a": a0, "b": a1}
                                     for dl, a, a0, a1, n in rows]}
    act.close()
    json.dump(out, open(os.path.join(CAP, "walk_probe2.json"), "w", encoding="utf-8"), indent=0)
    print("\n[done] -> .cap/walk_probe2.json", flush=True)


if __name__ == "__main__":
    main()
