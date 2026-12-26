# -*- coding: utf-8 -*-
"""抓一帧全屏缩略图到 .cap/<name>.png，供视觉复核。

用法（任意目录）:
    py -u ../prog/shot.py [name] [scale]
"""
import os
import subprocess
import sys

ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "shot"
    scale = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
    dev = "/data/local/tmp/_shot.png"
    subprocess.run([ADB, "-s", SER, "shell", "screencap -p %s" % dev], timeout=30)
    dst = os.path.join(CAP, "_%s_full.png" % name)
    subprocess.run([ADB, "-s", SER, "pull", dev, dst], timeout=60,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from PIL import Image
    im = Image.open(dst).convert("RGB")
    w = int(im.width * scale)
    h = int(im.height * scale)
    out = os.path.join(CAP, "%s.png" % name)
    im.resize((w, h), Image.LANCZOS).save(out)
    print("[shot] %s (%dx%d)" % (out, w, h))


if __name__ == "__main__":
    main()
