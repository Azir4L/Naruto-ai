# -*- coding: utf-8 -*-
"""长按摇杆：在 swipe 持续期间连续抓帧，看画面是否持续变化（=真的在走）。

用法: py -u holdseq.py x1 y1 x2 y2 ms [n]
输出每帧相对首帧的帧差，以及相邻帧之差。
"""
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", r"D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
CAP = os.environ.get("NRT_CAP") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cap")


def sh(cmd, timeout=40):
    r = subprocess.run([ADB, "-s", S, "shell", cmd], capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace").strip()


def grab(tag):
    p = os.path.join(CAP, tag + ".png")
    sh("screencap -p /data/local/tmp/_q.png")
    subprocess.run([ADB, "-s", S, "pull", "/data/local/tmp/_q.png", p],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(p).convert("L"), dtype=np.float32)


def fd(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


def main():
    x1, y1, x2, y2, ms = (int(v) for v in sys.argv[1:6])
    n = int(sys.argv[6]) if len(sys.argv) > 6 else 5
    base = grab("s0")
    p = subprocess.Popen([ADB, "-s", S, "shell", "input", "swipe",
                          str(x1), str(y1), str(x2), str(y2), str(ms)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    prev = base
    frames = []
    step = ms / 1000.0 / n
    for i in range(n):
        time.sleep(step)
        f = grab("s%d" % (i + 1))
        frames.append(f)
        print("t=%.2fs  vs_base %.2f   vs_prev %.2f" % ((i + 1) * step, fd(base, f), fd(prev, f)))
        prev = f
    p.wait()
    time.sleep(0.8)
    end = grab("sE")
    print("after release  vs_base %.2f   vs_last %.2f" % (fd(base, end), fd(prev, end)))


if __name__ == "__main__":
    main()
