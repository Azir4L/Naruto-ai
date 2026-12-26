#!/usr/bin/env python
"""
calibrate_touch.py — 反解「uinput 面板坐标 → 显示坐标」的仿射映射

做法：
  1. 抓一张基线帧
  2. 对每个测试点 (px, py)：rawdown → 等待 → 截图 → rawup → 量十字线交点
  3. 用「指针位置」覆盖层的十字线交点作为显示坐标真值
  4. 反解映射，打印 4 个候选 rotation 的误差，选最小的

依赖：pillow、numpy；设备侧 nrtact 正在 --sock 模式运行。

  py calibrate_touch.py
  py calibrate_touch.py --out ../.cap/calib.json
"""
import json
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ADB = r"D:/MuMu Player 12/shell/adb.exe"
SERIAL = "127.0.0.1:16416"
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
ENV = dict(os.environ, MSYS_NO_PATHCONV="1", MSYS2_ARG_CONV_EXCL="*")

PANEL_W, PANEL_H = 1440, 2560     # portrait 原生
DISP_W, DISP_H = 2560, 1440       # landscape 显示


def adb(*args, timeout=30):
    return subprocess.run([ADB, "-s", SERIAL, *args], capture_output=True,
                          env=ENV, timeout=timeout)


def sh(cmd):
    return adb("shell", f"su -c '{cmd}'")


def ctl(cmd):
    r = sh(f'/data/local/tmp/nrtctl "{cmd}"')
    if r.returncode != 0:
        raise RuntimeError(f"nrtctl {cmd} rc={r.returncode} {r.stderr[:200]}")


def shot(path):
    with open(path, "wb") as f:
        p = subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                           stdout=f, stderr=subprocess.DEVNULL, env=ENV, timeout=30)
    return path


def load(path):
    return np.array(Image.open(path).convert("RGB"), dtype=np.int16)


def cross_pos(base, held):
    diff = (np.abs(held - base).sum(axis=2) > 24)
    ch = diff.sum(axis=0)
    rh = diff.sum(axis=1)
    return int(np.argmax(ch)), int(np.argmax(rh)), int(ch.max()), int(rh.max())


def candidate_maps():
    """4 种 rotation 假设：返回 name -> (fx(px,py)->dx, fy(px,py)->dy)"""
    return {
        "rot0":  (lambda px, py: px, lambda px, py: py),
        "rot90": (lambda px, py: py, lambda px, py: PANEL_W - 1 - px),
        "rot180": (lambda px, py: PANEL_W - 1 - px, lambda px, py: PANEL_H - 1 - py),
        "rot270": (lambda px, py: PANEL_H - 1 - py, lambda px, py: px),
    }


def main():
    os.makedirs(CAP, exist_ok=True)
    pts = [(200, 400), (1200, 400), (200, 2100), (1200, 2100), (720, 1280)]

    base_p = shot(os.path.join(CAP, "cal0.png"))
    base = load(base_p)

    results = []
    for i, (px, py) in enumerate(pts):
        try:
            ctl(f"rawdown {px} {py}")
        except RuntimeError as e:
            print(f"!! {e}")
            return 1
        time.sleep(0.55)
        p = shot(os.path.join(CAP, f"cal{i+1}.png"))
        ctl("rawup")
        time.sleep(0.25)
        cx, cy, cpk, rpk = cross_pos(base, load(p))
        results.append({"panel": [px, py], "display": [cx, cy],
                        "col_peak": cpk, "row_peak": rpk, "png": os.path.basename(p)})
        print(f"panel({px:4d},{py:4d}) -> display({cx:4d},{cy:4d})  "
              f"col={cpk}/{DISP_H} row={rpk}/{DISP_W}")

    # 拟合
    best = None
    for name, (fx, fy) in candidate_maps().items():
        errs = []
        for r in results:
            px, py = r["panel"]
            dx, dy = r["display"]
            errs.append(abs(fx(px, py) - dx) + abs(fy(px, py) - dy))
        tot = sum(errs)
        print(f"{name:8s} total_err={tot:6d}  per_point={errs}")
        if best is None or tot < best[1]:
            best = (name, tot)

    out = {"panel": [PANEL_W, PANEL_H], "display": [DISP_W, DISP_H],
           "points": results, "best_rotation": best[0], "best_err": best[1]}

    # 用最小二乘再拟一次线性映射，验证是否就是纯旋转
    A = []
    bx = []
    by = []
    for r in results:
        px, py = r["panel"]
        dx, dy = r["display"]
        A.append([px, py, 1])
        bx.append(dx)
        by.append(dy)
    A = np.array(A, dtype=float)
    coef_x, *_ = np.linalg.lstsq(A, np.array(bx, dtype=float), rcond=None)
    coef_y, *_ = np.linalg.lstsq(A, np.array(by, dtype=float), rcond=None)
    out["lin_x"] = [round(float(v), 4) for v in coef_x]
    out["lin_y"] = [round(float(v), 4) for v in coef_y]
    print(f"lin dx = {out['lin_x']} · [px,py,1]")
    print(f"lin dy = {out['lin_y']} · [px,py,1]")

    dst = None
    for i, a in enumerate(sys.argv):
        if a == "--out" and i + 1 < len(sys.argv):
            dst = sys.argv[i + 1]
    dst = dst or os.path.join(CAP, "calib.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\nbest={best[0]} err={best[1]}  -> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
