"""奥义点视觉读数（正式版）—— 用「替身按钮下方那排橙色小点」

用户确认（m09941）：**替身按钮下面的橙色小点 = 当前奥义点数**（满 4 点）。

坐标（2560x1440，实测）：
  四个点沿左上→右下斜排，间距 x≈24 / y≈-13
  (1733,1375) (1757,1362) (1781,1349) (1805,1336)
  判据：窗口 ±9 内 「橙」像素占比 (r>200)&(60<g<190)&(b<90) > 0.30

备用读数：左上角血条下方 4 颗紫色菱形（y=178, x=242/288/334/380，亮度阈值 85）。
两个读数应当一致；不一致时以橙点为准（用户明确指定）。

    py orbs_hud.py               读当前
    py orbs_hud.py --loop 20     连读
    py orbs_hud.py --calib       打印每格占比/亮度
"""
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

# 2026-11-17 MuMu 迁移：adb/序列号统一走 adb_path（环境变量优先）。
# orbs_hud 常被当脚本直接跑（py orbs_hud.py），没有外层 sys.path 注入，这里补一次。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adb_path import find_adb, find_serial  # noqa: E402

ADB = find_adb()
SERIAL = find_serial()
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "_orb.png")

# 橙色小点（权威读数）—— 4 个点的实测质心
DOTS = [(1733, 1374), (1761, 1365), (1791, 1352), (1814, 1334)]
DOT_HALF = 10
# 战斗中受击闪白会把 4 颗点同时压到 0.26~0.29，用 0.30 会误判「全灭」；
# 真正灭灯实测 = 0.00，所以阈值降到 0.15 留足余量。
DOT_ON = 0.15

# 左上紫色菱形（备用读数）
SELF_Y, SELF_X0, SELF_DX = 178, 242, 46
SELF_ON = 85.0
HALF = 14

# 右上敌方菱形
OPP_Y, OPP_X0, OPP_DX = 150, 2110, 37
OPP_ON = 105.0


ORB_Y0, ORB_Y1 = 1322, 1386


def grab():
    """兼容老接口：返回整幅 RGB（慢，4.2 s）。新代码请用 orbs_fast()。"""
    return _grab_png()


PIP_Y0, PIP_Y1 = 134, 196        # 敌方(150) + 我方(178) 菱形，HALF=14 各留 2px 余量


def grab_state_bands():
    """一次往返取 血条 / 双菱形 / 奥义点 三段。

    返回 (hp_band, pip_band, orb_band)；失败抛异常由调用方兜底。
    """
    import fastshot as FS
    return tuple(FS.grab_multi([(FS.HP_Y0, FS.HP_Y1),
                                (PIP_Y0, PIP_Y1),
                                (ORB_Y0, ORB_Y1)]))


def orbs_diamond_from(band, y0=PIP_Y0):
    return sum(1 for i in range(4)
               if lum_band(band, y0, SELF_X0 + i * SELF_DX, SELF_Y) > SELF_ON)


def enemy_orbs_from(band, y0=PIP_Y0):
    return sum(1 for i in range(4)
               if lum_band(band, y0, OPP_X0 + i * OPP_DX, OPP_Y) > OPP_ON)


def orbs_fast():
    """一次 raw 截图（0.25 s）直接给出 (orbs, detail)。"""
    import fastshot as FS
    band = FS.grab_rows(ORB_Y0, ORB_Y1)
    return FS.orbs_from(band, detail=True)


def _grab_png():
    for _ in range(4):
        subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                       stdout=open(CAP, "wb"), timeout=60)
        try:
            im = Image.open(CAP)
            im.load()
            return np.array(im.convert("RGB"))
        except OSError:
            continue
    raise RuntimeError("screencap 反复失败")


def lum(im, x, y):
    c = im[y - HALF:y + HALF, x - HALF:x + HALF].astype(float)
    L = c[:, :, 0] * 0.299 + c[:, :, 1] * 0.587 + c[:, :, 2] * 0.114
    return float(L.mean())


def dot_ratio(im, x, y):
    c = im[y - DOT_HALF:y + DOT_HALF, x - DOT_HALF:x + DOT_HALF].astype(int)
    r, g, b = c[:, :, 0], c[:, :, 1], c[:, :, 2]
    return float(((r > 200) & (g > 60) & (g < 190) & (b < 90)).mean())


def orbs(im=None):
    """我方奥义点（0..4）—— 橙色小点"""
    if im is None:
        im = grab()
    rs = [dot_ratio(im, x, y) for x, y in DOTS]
    return sum(1 for v in rs if v > DOT_ON)


def orbs_ratios(im=None):
    if im is None:
        im = grab()
    return [dot_ratio(im, x, y) for x, y in DOTS]


def orbs_diamond(im=None):
    """我方奥义点（备用：左上紫菱形）"""
    if im is None:
        im = grab()
    return sum(1 for i in range(4) if lum(im, SELF_X0 + i * SELF_DX, SELF_Y) > SELF_ON)


def lum_band(band, y0, x, y):
    """在窄带（只有 y0..y1 行）上算亮度；band 是 (y1-y0, W, 4) 的 uint8 数组。"""
    yy = y - y0
    c = band[yy - HALF:yy + HALF, x - HALF:x + HALF].astype(float)
    L = c[:, :, 0] * 0.299 + c[:, :, 1] * 0.587 + c[:, :, 2] * 0.114
    return float(L.mean())


def orbs_diamond_fast():
    """我方紫菱形（走 fastshot 窄带，约 227 ms）"""
    import fastshot as _FS
    y0, y1 = SELF_Y - HALF - 2, SELF_Y + HALF + 3
    band = _FS.grab_rows(y0, y1)
    return sum(1 for i in range(4)
               if lum_band(band, y0, SELF_X0 + i * SELF_DX, SELF_Y) > SELF_ON)


def enemy_orbs_fast():
    """敌方橙金菱形（走 fastshot 窄带，约 227 ms）"""
    import fastshot as _FS
    y0, y1 = OPP_Y - HALF - 2, OPP_Y + HALF + 3
    band = _FS.grab_rows(y0, y1)
    return sum(1 for i in range(4)
               if lum_band(band, y0, OPP_X0 + i * OPP_DX, OPP_Y) > OPP_ON)


def enemy_orbs(im=None):
    if im is None:
        im = grab()
    return sum(1 for i in range(4)
               if lum(im, OPP_X0 + i * OPP_DX, OPP_Y) > OPP_ON)


def main():
    if "--calib" in sys.argv:
        im = grab()
        print("橙色小点占比: %s  → %d/4"
              % (" ".join("%.2f" % v for v in orbs_ratios(im)), orbs(im)))
        print("紫色菱形亮度: %s  → %d/4"
              % (" ".join("%.0f" % lum(im, SELF_X0 + i * SELF_DX, SELF_Y) for i in range(4)),
                 orbs_diamond(im)))
        print("敌方菱形亮度: %s  → %d/4"
              % (" ".join("%.0f" % lum(im, OPP_X0 + i * OPP_DX, OPP_Y) for i in range(4)),
                 enemy_orbs(im)))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--loop":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
        for i in range(n):
            im = grab()
            print("%2ds  self %d/4 (%s)  opp %d/4"
                  % (i, orbs(im), " ".join("%.2f" % v for v in orbs_ratios(im)),
                     enemy_orbs(im)))
            time.sleep(0.8)
        return
    im = grab()
    print("self %d/4 (%s)  diamond %d/4  opp %d/4"
          % (orbs(im), " ".join("%.2f" % v for v in orbs_ratios(im)),
             orbs_diamond(im), enemy_orbs(im)))


if __name__ == "__main__":
    main()
