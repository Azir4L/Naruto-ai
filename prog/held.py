# -*- coding: utf-8 -*-
"""在 swipe 进行中抓帧，判断「按住拖摇杆」到底有没有被游戏消费。

用法: py -u held.py x1 y1 x2 y2 ms [mid_ms]
流程: 抓 A → 后台起 swipe → 等 mid_ms → 抓 B（仍在按）→ 等 swipe 结束 → 抓 C
报告 A/B、A/C 的帧差，并裁一张 B 的人物区图供人眼确认。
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
    sh("screencap -p /data/local/tmp/_h.png")
    subprocess.run([ADB, "-s", S, "pull", "/data/local/tmp/_h.png", p],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(p).convert("L"), dtype=np.float32), p


def fd(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


def main():
    x1, y1, x2, y2, ms = (int(v) for v in sys.argv[1:6])
    mid = int(sys.argv[6]) if len(sys.argv) > 6 else max(300, ms // 2)
    a, _ = grab("hA")
    t0 = time.time()
    p = subprocess.Popen([ADB, "-s", S, "shell", "input", "swipe",
                          str(x1), str(y1), str(x2), str(y2), str(ms)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(mid / 1000.0)
    b, pb = grab("hB")
    p.wait()
    time.sleep(0.6)
    c, _ = grab("hC")
    print("[swipe] %d %d -> %d %d  %dms  mid=%dms" % (x1, y1, x2, y2, ms, mid))
    print("[A..B held] %.3f   [A..C after] %.3f   elapsed %.2fs" % (fd(a, b), fd(a, c), time.time() - t0))
    print("[file] %s" % pb)


if __name__ == "__main__":
    main()
