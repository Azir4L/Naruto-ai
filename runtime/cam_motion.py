"""cam_motion.py —— 用相位相关测相机位移，反推我方角色的移动轴与角

为什么这样做
------------
训练场相机跟随我方角色：角色在屏幕上几乎不动，动的是背景。
于是「背景整体平移量」= 我方世界位移的负向投影。这比截图上找角色可靠得多
（角色被特效、血条、UI 覆盖，且相机跟随时屏幕上本就不动）。

工具：cv2.phaseCorrelate，只在中间区带做（避开顶栏/底栏/HUD/摇杆盘）。

输出：给每个方向一份 (dx, dy) 屏幕位移，再归一化成角度与幅度，
用于**验收摇杆修正**：8 个方向的角度应当间隔 45°、幅度应当相等。
"""
import json
import math
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "cam_motion.json")

# 中间区带：避开顶栏(y<200)、HUD 底部(y>1150)、左侧摇杆(x<700)、右侧技能(x>1900)
ROI = dict(x0=760, x1=1860, y0=260, y1=1080)


def grab():
    import shot
    return shot.full().astype(np.uint8)


def gray(img):
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    return g[ROI["y0"]:ROI["y1"], ROI["x0"]:ROI["x1"]].astype(np.float32)


def shift(a, b):
    """返回 (dx, dy) —— b 相对 a 的平移量（像素）"""
    (dx, dy), resp = cv2.phaseCorrelate(gray(a), gray(b))
    return float(dx), float(dy), float(resp)


def settle(n=2, gap=0.05):
    last = grab()
    for _ in range(n):
        time.sleep(gap)
        last = grab()
    return last


def measure(push, release, hold=1.0, wait=0.12):
    """push/release 是回调；返回屏幕位移 (dx,dy)"""
    a = settle()
    push()
    time.sleep(hold)
    b = grab()
    release()
    time.sleep(wait)
    dx, dy, resp = shift(a, b)
    return dx, dy, resp


def run_stick(channel="stick", hold=1.0):
    import nrtnet
    import nrt_stick as S

    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    label = "摇杆 setstick+move"
    if channel == "keys":
        import nrt_keys as K
        label = "键盘 WASD"
        hwnd = K.focus()
        print("雷电窗口 %s" % hwnd)

    # 先静置基线（相机是否静止）
    b0 = settle(3)
    time.sleep(0.6)
    b1 = grab()
    ddx, ddy, dresp = shift(b0, b1)
    print("静置基线漂移 dx=%.2f dy=%.2f resp=%.3f" % (ddx, ddy, dresp))

    print("\n  通道=%s  hold=%.2fs  ROI=%s" % (label, hold, ROI))
    print("  dir  想要    屏幕位移(dx,dy)     背景角   resp   世界角(反向)   误差")
    rows = []
    for i, nm in enumerate(S.NAMES):
        if channel == "stick":
            def push(i=i):
                act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(round(S.radius_for(i)))))
                time.sleep(0.04)
                act.send("move %d" % i)

            def release():
                act.send("move 8")
                act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(S.R)))
        else:
            import nrt_keys as K

            def push(i=i):
                for k in K.DIR_KEYS[i]:
                    K.down(k)

            def release(i=i):
                for k in reversed(K.DIR_KEYS[i]):
                    K.up(k)

        dx, dy, resp = measure(push, release, hold=hold)
        mag = math.hypot(dx, dy)
        # 背景往 → 移动，说明相机往 ← 移（角色往 ←）；世界角 = 背景位移角 + 180
        bg = math.degrees(math.atan2(dx, -dy)) % 360.0
        world = (bg + 180.0) % 360.0
        want = i * 45.0
        err = (world - want + 180) % 360 - 180
        print("  %-3s %6.1f° (%7.2f,%7.2f) %6.1f°  %.3f  %6.1f°  %+6.1f°   |v|=%.1f"
              % (nm, want, dx, dy, bg, resp, world, err, mag))
        rows.append(dict(dir=nm, want=want, dx=dx, dy=dy, resp=resp,
                         bg=bg, world=world, err=err, mag=mag))
        time.sleep(0.35)

    good = [r for r in rows if r["resp"] > 0.25 and r["mag"] > 3.0]
    print("\n  可信方向 %d/8" % len(good))
    if good:
        print("  最大角度误差 %.1f°   平均 %.1f°   幅度 %.1f~%.1f px"
              % (max(abs(r["err"]) for r in good),
                 sum(abs(r["err"]) for r in good) / len(good),
                 min(r["mag"] for r in good), max(r["mag"] for r in good)))
    json.dump(dict(channel=channel, hold=hold, roi=ROI, t=time.time(), rows=rows),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("写入 %s" % OUT)
    return rows


if __name__ == "__main__":
    ch = "keys" if "--keys" in sys.argv else "stick"
    hold = 1.0
    for a in sys.argv[1:]:
        if a.startswith("--hold="):
            hold = float(a.split("=", 1)[1])
    run_stick(channel=ch, hold=hold)
