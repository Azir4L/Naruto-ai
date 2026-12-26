"""stick_probe.py —— 8 方向实测：帽子画到哪里、游戏走成什么角

为什么要实测而不是只算几何
--------------------------
`nrtact.c` 是 `(cx + dx*dir*r, cy + dy*dir*r)` 放触点。
游戏的摇杆有**圆盘半径上限**：触点出圈会被 clamp 到圈上，
所以实际方向 = 真中心 → clamp 后触点的方向，不是我们想的方向。

脚本对每个方向：
  1. 下发 `move d`
  2. 连拍 3 帧取中位数（压掉特效噪声）
  3. 在暗盘内找帽子的亮块质心 = 游戏实际收到的触点位置
  4. 反算角度，与期望 45° 比较

用法
----
    py stick_probe.py                # 用当前生效的 setstick 参数
    py stick_probe.py --set 450 1120 150   # 先改参数再测
"""
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrtnet  # noqa: E402

WIN = dict(x0=200, x1=800, y0=830, y1=1420)
DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]
NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

PLATE = dict(cx=450.0, cy=1120.0, r=195.0)   # 中位帧拟合：x 251..649 / y 930..1309


def median_frame(n=3, gap=0.09):
    fs = [shot.full().astype(np.uint8) for _ in range(n)]
    for _ in range(n - 1):
        time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def knob(im, plate=PLATE):
    """暗盘内最亮的连通块质心（全分辨率）"""
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inside = ((xx - plate["cx"]) ** 2 + (yy - plate["cy"]) ** 2) < (plate["r"] * 0.90) ** 2
    m = (g > 158) & inside
    if m.sum() < 800:
        return None
    ys, xs = np.nonzero(m)
    # 用质心 + 二次中心修正（亮块近似圆形）
    return (float(xs.mean() + x0), float(ys.mean() + y0), int(m.sum()))


def plate_fit(im):
    """暗盘 bbox 拟合中心与半径"""
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    m = g < 150
    ys, xs = np.nonzero(m)
    sel = (xs > 40) & (xs < 470) & (ys > 60) & (ys < 490)
    xs, ys = xs[sel], ys[sel]
    if len(xs) < 3000:
        return None
    cx = (xs.min() + xs.max()) / 2.0 + x0
    cy = (ys.min() + ys.max()) / 2.0 + y0
    return dict(cx=float(cx), cy=float(cy),
                r=float(((xs.max() - xs.min()) + (ys.max() - ys.min())) / 4.0))


def run(setp=None, n=3):
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.35)
    if setp:
        act.send("setstick %d %d %d" % setp)
        time.sleep(0.3)
        print("[probe] setstick %d %d %d" % setp)

    # 1) 盘子几何
    im0 = median_frame(n)
    p = plate_fit(im0) or PLATE
    print("[probe] 暗盘拟合 中心 (%.1f, %.1f)  半径 %.1f" % (p["cx"], p["cy"], p["r"]))
    k0 = knob(im0, p)
    print("[probe] 回中帽子 %s" % ("(%.1f, %.1f)" % (k0[0], k0[1]) if k0 else "N/A"))

    # 2) 八向
    print("\n  dir  帽子位置            距盘心   实测角   期望    误差   亮块px")
    rows = []
    for i, nm in enumerate(NAMES):
        act.send("move %d" % i)
        time.sleep(0.14)
        im = median_frame(n)
        act.send("move 8")
        time.sleep(0.10)
        k = knob(im, p)
        if not k:
            print("  %-3s  测不到" % nm)
            rows.append((i, nm, None, None, None, None, 0))
            continue
        vx, vy = k[0] - p["cx"], k[1] - p["cy"]
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        d = math.hypot(vx, vy)
        rows.append((i, nm, k, d, ang, err, k[2]))
        print("  %-3s (%6.1f,%6.1f)  %6.1f  %6.1f° %6.1f°  %+6.1f°  %5d"
              % (nm, k[0], k[1], d, ang, want, err, k[2]))
    act.send("reset")

    ok = [r for r in rows if r[5] is not None]
    if ok:
        print("\n  最大 |误差| = %.1f°   平均 |误差| = %.1f°"
              % (max(abs(r[5]) for r in ok), sum(abs(r[5]) for r in ok) / len(ok)))
        print("  最大推程 %.1f px  最小推程 %.1f px"
              % (max(r[3] for r in ok), min(r[3] for r in ok)))
    return p, rows


def main():
    setp = None
    if "--set" in sys.argv:
        j = sys.argv.index("--set")
        setp = tuple(int(float(v)) for v in sys.argv[j + 1:j + 4])
    run(setp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
