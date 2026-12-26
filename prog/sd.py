# -*- coding: utf-8 -*-
"""走位/手势差分测试：抓帧 → 发手势 → 抓帧 → 报帧差。

用法:
  py -u sd.py swipe x1 y1 x2 y2 ms
  py -u sd.py tap x y
  py -u sd.py motionevent DOWN|MOVE|UP x y
  py -u sd.py key KEYCODE
  py -u sd.py raw '<shell command>'
所有坐标是设备原生 2560x1440。
帧差口径与 act_guard 一致：[::4,::4] 灰度均值绝对差。
待机基线 0.6~1.4；真实位移 27~32；UI 弹窗 60+。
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
TMP = os.path.join(CAP, "_sd.png")


def sh(cmd, timeout=40):
    r = subprocess.run([ADB, "-s", S, "shell", cmd], capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace").strip()


def grab():
    sh("screencap -p /data/local/tmp/_sd.png")
    subprocess.run([ADB, "-s", S, "pull", "/data/local/tmp/_sd.png", TMP],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(TMP).convert("L"), dtype=np.float32)


def fd(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


def gesture(argv):
    if argv[0] == "swipe":
        x1, y1, x2, y2, ms = (int(v) for v in argv[1:6])
        return "input swipe %d %d %d %d %d" % (x1, y1, x2, y2, ms), ms / 1000.0 + 0.35
    if argv[0] == "tap":
        return "input tap %d %d" % (int(argv[1]), int(argv[2])), 0.45
    if argv[0] == "motionevent":
        return "input motionevent %s %d %d" % (argv[1].upper(), int(argv[2]), int(argv[3])), 0.30
    if argv[0] == "key":
        return "input keyevent %s" % argv[1], 0.5
    if argv[0] == "raw":
        return argv[1], 0.6
    raise SystemExit("unknown gesture %r" % argv[0])


def main():
    cmd, wait = gesture(sys.argv[1:])
    a = grab()
    t0 = time.time()
    sh(cmd)
    time.sleep(wait)
    b = grab()
    print("[cmd] %s" % cmd)
    print("[wait] %.2fs  total %.2fs" % (wait, time.time() - t0))
    print("[diff] %.3f" % fd(a, b))


if __name__ == "__main__":
    main()
