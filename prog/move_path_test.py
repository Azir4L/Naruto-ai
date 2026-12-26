# -*- coding: utf-8 -*-
"""H9b：接管路径下发 move_* 时，用 `move <d>` 还是 `act1 <d>` 才真走？

## 为什么单独验
`nrt_hold.press(act, idx)` 对 `idx 0..7` 走的是 `act.send("act1 %d" % a)`
（见 `nrt_hold.py:172-174`），而 `Expert.press_move(d)` 走的是
`act.send("move %d" % d)` + 保持。

历史实测（`autoplay.py:2729-2738` 的 docstring）已经证明：
    `act1 <dir>` 每拍真实位移只有 0.02~0.07 身位（still 基线 0.06），
    `move <dir>` 在同一站位能走 30+ 帧差 = 真位移。

如果接管按 `nrt_hold.press` 下发 move_*，网络学到的「走位」在设备上
等于**原地不动** —— 那 H9a 加回走位类别就白加了。本脚本用帧差直接判。

用法：
    cd runtime && py -u ../prog/move_path_test.py [--dir 6] [--n 3]
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import numpy as np
import nrtnet
import nrt_hold as H
import act_guard


def frame(adb=None):
    """抓一帧灰度（直接复用 act_guard 的私有 `_frame`，口径逐位一致）。"""
    return act_guard._frame()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=int, default=6)
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--hold", type=float, default=0.6)
    a = ap.parse_args()

    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.8)

    print("[path] 对照：先测 still 基线")
    base = []
    for _ in range(3):
        f0 = frame()
        time.sleep(0.45)
        f1 = frame()
        if f0 is not None and f1 is not None:
            base.append(act_guard.frame_diff(f0, f1))
    print("[path] still 帧差 %s  中位 %.2f"
          % (" ".join("%.2f" % x for x in base), float(np.median(base)) if base else -1))

    for mode in ("act1", "move"):
        vals = []
        for _ in range(a.n):
            act.send("reset")
            time.sleep(0.5)
            f0 = frame()
            if mode == "act1":
                H.press(act, a.dir)          # 接管路径现状
            else:
                act.send("move %d" % a.dir)  # Expert.press_move 的做法
            time.sleep(a.hold)
            f1 = frame()
            act.send("move 8")
            act.send("act1 8")
            time.sleep(0.4)
            if f0 is not None and f1 is not None:
                vals.append(act_guard.frame_diff(f0, f1))
        med = float(np.median(vals)) if vals else -1
        verdict = "真走" if med > 12.0 else ("疑似走" if med > 4.0 else "没走")
        print("[path] %-4s 帧差 %s  中位 %.2f  → %s"
              % (mode, " ".join("%.2f" % x for x in vals), med, verdict))

    print("")
    print("判读：`move` 中位应 >12（历史真走 27~32），`act1` 若只有 1~2 就是原地抖。")
    print("若 act1 无效而 move 有效 → 接管必须用 `act.send('move d')`，")
    print("不能走 `nrt_hold.press`（它对 0..7 发 act1）。")
    act.close()


if __name__ == "__main__":
    main()
