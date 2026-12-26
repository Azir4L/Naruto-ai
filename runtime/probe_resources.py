"""
probe_resources.py —— 用「资源模型」标定技能可用性（替代视觉判 CD）

结论先行（已实测）：
  * 三技能：黄色倒计时 12.0s → 本地计时器
  * 二技能：无固定 CD，取决于能量条（满 0.92 / 用掉后 0.47 / 约 13s 回满）
  * 一技能：不消耗能量，本脚本量它的真实 CD

判据用 **grey（灰雾占比）** 而不是 sat：就绪时 grey 很低（0.06~0.19），
冷却时升到 0.3~0.66，分离度比 sat 更干净。为抗特效叠加误判，
判定「就绪」要求 grey 在最近 K 帧里的**中位数**低于阈值。

    py probe_resources.py --act 10 --trials 3
    py probe_resources.py --report          # 只跑资源快照，不按键
"""
import argparse
import json
import os
import sys
import time
from collections import deque

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nrtnet import ActClient, CapClient
import nrt_actions as A
import nrt_obs

# 各按钮「就绪」的 grey 上界（实测中位值）
GREY_READY = {"skill1": 0.15, "skill2": 0.25, "skill3": 0.15, "attack": 1.0}
# 能量门槛：二技能消耗约 0.45，所以低于 0.55 就不能放
ENERGY_FLOOR = 0.55


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=A.SKILL1)
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--max-wait", type=float, default=35.0)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()

    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}x{c}")

    if a.report:
        _, fr = cap.next_frame()
        st = ex.state(fr)
        print(json.dumps(st, ensure_ascii=False, indent=2))
        print(f"energy_floor={ENERGY_FLOOR} (二技能需要这么多能量)")
        return

    name = A.name_of(a.act)
    btn = A.BTN_NAME_OF[a.act]
    thr = GREY_READY[btn]
    hist = deque(maxlen=3)

    def sample():
        _, fr = cap.next_frame()
        sat, grey, yellow = ex.btn_features(fr, btn)
        return float(sat or 0), float(grey or 1.0), ex.chakra_self(fr)

    def ready():
        """连续 3 帧 grey 中位数 < thr 且能量够（skill2）"""
        while len(hist) < 3:
            hist.append(sample())
        g = float(np.median([x[1] for x in hist]))
        ch = hist[-1][2]
        ok = g < thr
        if btn == "skill2":
            ok = ok and ch >= ENERGY_FLOOR
        return ok, g, ch

    print(f"{name} btn={btn} grey_ready<{thr}" + (
        f" energy>={ENERGY_FLOOR}" if btn == "skill2" else ""))
    act.send("act1 8")

    results = []
    for k in range(a.trials):
        t0 = time.time()
        while time.time() - t0 < a.max_wait:
            hist.append(sample())
            ok, g, ch = ready()
            if ok:
                break
        else:
            print(f"trial{k}: {a.max_wait}s 内没等到就绪（grey={g:.3f} chakra={ch:.3f}）")
            break
        print(f"trial{k}: 就绪 grey={g:.3f} chakra={ch:.3f} → 按下 {name}")
        act.send(f"act1 {a.act}")
        t_press = time.time()
        dur = None
        # 按下后前 1.2s 一定不可能是就绪（前摇），先消耗掉
        time.sleep(1.2)
        while time.time() - t_press < a.max_wait:
            hist.append(sample())
            ok, g, ch = ready()
            if ok:
                dur = time.time() - t_press
                print(f"  恢复就绪 @ {dur:.2f}s  grey={g:.3f} chakra={ch:.3f}")
                break
        if dur is None:
            print("  超时未恢复")
            break
        results.append(round(dur, 2))

    if results:
        print(f"\n{name} 实测恢复时间: {results}  中位数={float(np.median(results)):.2f}s")


if __name__ == "__main__":
    main()
