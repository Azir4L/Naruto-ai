"""stick_disp.py —— 用「角色屏幕位移」实测 8 向真实走向（游戏真值，不猜 UI）

为什么不用摇杆帽子反推
----------------------
帽子是渲染出来的，亮斑尺寸随特效变化（实测同一次探针里 13k~33k px），
质心会被邻近亮效拉偏，误差假象很大。**角色实际往哪走**才是唯一可信判据。

做法：每个方向
  1. 拍 A（nrt_ring 定位我方脚下中心）
  2. move d 按住 0.45 s，松开
  3. 等 0.25 s 稳定，拍 B
  4. 屏幕位移向量 → 反算角度，与期望 45° 比
  5. 反向走同样时长回到原位，避免撞墙累积

用法
----
    py stick_disp.py
    py stick_disp.py --set 455 1105 150
    py stick_disp.py --set 455 1105 200 --hold 0.4
"""
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrt_ring  # noqa: E402
import nrtnet  # noqa: E402

NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
OPP = {0: 4, 1: 5, 2: 6, 3: 7, 4: 0, 5: 1, 6: 2, 7: 3}


def locate_self(tries=3):
    for _ in range(tries):
        b = shot.full()
        loc = nrt_ring.locate(b)
        if loc and loc.get("self_px"):
            return loc["self_px"]
        time.sleep(0.08)
    return None


def one_dir(act, d, hold=0.45, settle=0.25):
    a = locate_self()
    if not a:
        return None
    act.send("move %d" % d)
    time.sleep(hold)
    act.send("move 8")
    time.sleep(settle)
    b = locate_self()
    if not b:
        return None
    return (a[0], a[1]), (b[0], b[1])


def run(setp=None, hold=0.45, rounds=1):
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.4)
    if setp:
        act.send("setstick %d %d %d" % setp)
        time.sleep(0.3)
        print("[disp] setstick %d %d %d" % setp)
    else:
        print("[disp] 使用当前生效参数")

    acc = {i: [] for i in range(8)}
    for _ in range(rounds):
        for i in range(8):
            r = one_dir(act, i, hold=hold)
            if r:
                acc[i].append(r)
            # 反向回到原位
            act.send("move %d" % OPP[i])
            time.sleep(hold)
            act.send("move 8")
            time.sleep(0.18)

    print("\n  dir  屏幕Δ(px)          位移   实测角   期望     误差")
    errs = []
    mags = []
    for i in range(8):
        if not acc[i]:
            print("  %-3s  测不到" % NAMES[i])
            continue
        dxs = [b[0] - a[0] for a, b in acc[i]]
        dys = [b[1] - a[1] for a, b in acc[i]]
        dx, dy = float(np.median(dxs)), float(np.median(dys))
        mag = math.hypot(dx, dy)
        if mag < 1.5:
            print("  %-3s (%+6.1f,%+6.1f)  %5.1f    —— 没动" % (NAMES[i], dx, dy, mag))
            continue
        ang = math.degrees(math.atan2(dx, -dy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        errs.append(err)
        mags.append(mag)
        print("  %-3s (%+6.1f,%+6.1f)  %5.1f  %6.1f° %6.1f°  %+6.1f°"
              % (NAMES[i], dx, dy, mag, ang, want, err))
    act.send("reset")
    if errs:
        print("\n  平均|误差| %.1f°   最大|误差| %.1f°   位移中位 %.1f px"
              % (sum(abs(e) for e in errs) / len(errs), max(abs(e) for e in errs),
                 float(np.median(mags))))
    return errs


def main():
    setp = None
    hold = 0.45
    if "--set" in sys.argv:
        j = sys.argv.index("--set")
        setp = tuple(int(float(v)) for v in sys.argv[j + 1:j + 4])
    if "--hold" in sys.argv:
        hold = float(sys.argv[sys.argv.index("--hold") + 1])
    run(setp, hold)
    return 0


if __name__ == "__main__":
    sys.exit(main())
