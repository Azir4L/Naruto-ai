"""奥义点视觉读数（4 个青蓝菱形，HUD 右上）

位置来自 `.cap/a1.png` / `a2.png`（裁剪 `im[100:260, 1850:2560]` 再放大 2 倍）：
  裁剪图里菱形中心约 x=520/620/715/810（放大 2 倍后），y≈100
  → 原图坐标 x = 1850 + 520/2 = 2110 ... 依次 2110/2160/2207/2255，y = 100+50 = 150

判据：青色发光 `(b>140)&(g>120)&(r<120)`，每个菱形窗口内占比 > 0.25 即「亮」。

    py orbs_bar.py               打印当前读数
    py orbs_bar.py shot.png      读指定文件
"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "_ob.png")

# 菱形中心与半径（原图 2560x1440）
CENTERS = [(2110, 150), (2158, 150), (2206, 150), (2254, 150)]
HALF_W, HALF_H = 22, 16


def grab():
    subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                   stdout=open(CACHE, "wb"), timeout=60)
    for _ in range(4):
        try:
            im = Image.open(CACHE)
            im.load()
            return np.array(im.convert("RGB"))
        except OSError:
            subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                           stdout=open(CACHE, "wb"), timeout=60)
    raise RuntimeError("screencap 反复失败")


def read(im):
    """返回 (亮灯数, 每个灯占比)"""
    out = []
    for x, y in CENTERS:
        c = im[y - HALF_H:y + HALF_H, x - HALF_W:x + HALF_W].astype(int)
        r, g, b = c[:, :, 0], c[:, :, 1], c[:, :, 2]
        m = (b > 140) & (g > 110) & (r < 130)
        out.append(float(m.mean()))
    n = sum(1 for v in out if v > 0.25)
    return n, out


def main():
    if len(sys.argv) > 1:
        im = np.array(Image.open(sys.argv[1]).convert("RGB"))
    else:
        im = grab()
    n, ratios = read(im)
    print("奥义点 %d / 4   占比 %s" % (n, " ".join("%.2f" % v for v in ratios)))
    return n


if __name__ == "__main__":
    main()
