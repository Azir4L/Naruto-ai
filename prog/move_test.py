# -*- coding: utf-8 -*-
"""用 nrtact（uinput 虚拟触摸屏）测每个方向是否真的让角色移动。

用法: cd runtime && py -u ../prog/move_test.py [dirs]
默认测 6,2,4,0（E,W,S,N）。每向：抓帧 → move → 等 1.2s 抓帧 → move 8 → 帧差。
"""
import os
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import nrtnet  # noqa: E402

ADB = nrtnet.ADB if hasattr(nrtnet, "ADB") else r"D:/leidian/LDPlayer14/adb.exe"
S = "emulator-5554"
CAP = os.environ.get("NRT_CAP") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cap")
import subprocess  # noqa: E402


def grab(tag):
    p = os.path.join(CAP, tag + ".png")
    subprocess.run([ADB, "-s", S, "shell", "screencap -p /data/local/tmp/_m.png"],
                   capture_output=True, timeout=40)
    subprocess.run([ADB, "-s", S, "pull", "/data/local/tmp/_m.png", p],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(p).convert("L"), dtype=np.float32)


def fd(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


def main():
    dirs = [int(x) for x in (sys.argv[1:] or ["6", "2", "4", "0"])]
    a = nrtnet.ActClient()
    print("[probe]", repr(a.probe()))
    a.send("reset")
    time.sleep(0.4)
    for d in dirs:
        base = grab("m0")
        a.send("move %d" % d)
        time.sleep(1.2)
        mid = grab("m1")
        a.send("move 8")
        time.sleep(0.6)
        after = grab("m2")
        print("[dir %d] held %.2f   after %.2f" % (d, fd(base, mid), fd(base, after)))
        time.sleep(0.4)
    a.close()


if __name__ == "__main__":
    main()
