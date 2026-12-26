"""stick_truth.py —— 用相位相关测「相机平移」反推我方真实移动方向（游戏真值）

为什么不用角色屏幕坐标
----------------------
训练场相机跟随我方，**我方在屏幕上基本不动，动的是背景**。
所以「我方屏幕位移」≈0，测不出方向（stick_disp.py 全 N/A 的原因）。

正确判据：相机平移向量 Δ，我方世界位移 ≈ −Δ。
Δ 用 FFT 相位相关求，只依赖像素强度，不受颜色阈值/特效影响。

用法
----
    py stick_truth.py                      # 测当前生效参数
    py stick_truth.py --set 456 1107 173   # 改参数后测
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

NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
OPP = {0: 4, 1: 5, 2: 6, 3: 7, 4: 0, 5: 1, 6: 2, 7: 3}

# 只取战场中段，避开顶栏/血条/技能图标/摇杆
ROI = dict(x0=520, x1=2040, y0=380, y1=1180)


def gray(im):
    x0, x1, y0, y1 = ROI["x0"], ROI["x1"], ROI["y0"], ROI["y1"]
    a = im[y0:y1, x0:x1].astype(np.float32)
    g = a.mean(axis=2)
    return g - g.mean()


def shift(a, b, max_shift=340):
    """相位相关求 b 相对 a 的平移 (dx, dy)。返回值是 b = a 平移 (dx,dy)。"""
    h, w = a.shape
    H = 1 << int(np.ceil(np.log2(max(h, w))))
    A = np.fft.rfft2(a, s=(H, H))
    B = np.fft.rfft2(b, s=(H, H))
    R = A * np.conj(B)
    R /= np.maximum(np.abs(R), 1e-9)
    c = np.fft.irfft2(R, s=(H, H))
    c = np.fft.fftshift(c)
    cy, cx = H // 2, H // 2
    win = c[cy - max_shift:cy + max_shift, cx - max_shift:cx + max_shift]
    py, px = np.unravel_index(np.argmax(win), win.shape)
    dy = py - max_shift
    dx = px - max_shift
    peak = float(win[py, px])
    # 亚像素抛物线插值
    def sub(vm, v0, vp):
        d = vm - 2 * v0 + vp
        return 0.0 if abs(d) < 1e-9 else 0.5 * (vm - vp) / d
    if 1 <= py < win.shape[0] - 1:
        dy += sub(win[py - 1, px], win[py, px], win[py + 1, px])
    if 1 <= px < win.shape[1] - 1:
        dx += sub(win[py, px - 1], win[py, px], win[py, px + 1])
    return float(dx), float(dy), peak


def run(setp=None, hold=0.42, settle=0.30):
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.4)
    if setp:
        act.send("setstick %d %d %d" % setp)
        time.sleep(0.3)
        print("[truth] setstick %d %d %d" % setp)
    else:
        print("[truth] 当前生效参数")

    print("\n  dir  相机Δ(px)           |Δ|   我方走向   想要     误差")
    errs, mags = [], []
    for i in range(8):
        a = gray(shot.full())
        act.send("move %d" % i)
        time.sleep(hold)
        act.send("move 8")
        time.sleep(settle)
        b = gray(shot.full())
        dx, dy, pk = shift(a, b)
        if math.hypot(dx, dy) < 1.2:
            print("  %-3s (%+6.1f,%+6.1f)  %5.1f   没动 (peak %.3f)" % (NAMES[i], dx, dy,
                                                                      math.hypot(dx, dy), pk))
            continue
        # 相机右移 → 我方左移
        wx, wy = -dx, -dy
        mag = math.hypot(wx, wy)
        ang = math.degrees(math.atan2(wx, -wy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        errs.append(err)
        mags.append(mag)
        print("  %-3s (%+6.1f,%+6.1f)  %5.1f  %6.1f°  %6.1f°  %+6.1f°"
              % (NAMES[i], dx, dy, mag, ang, want, err))
        # 反向回原位
        act.send("move %d" % OPP[i])
        time.sleep(hold)
        act.send("move 8")
        time.sleep(0.20)
    act.send("reset")
    if errs:
        print("\n  平均|误差| %.1f°   最大|误差| %.1f°   |Δ| 中位 %.1f px"
              % (sum(abs(e) for e in errs) / len(errs), max(abs(e) for e in errs),
                 float(np.median(mags))))
    return errs


def main():
    setp = None
    if "--set" in sys.argv:
        j = sys.argv.index("--set")
        setp = tuple(int(float(v)) for v in sys.argv[j + 1:j + 4])
    run(setp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
