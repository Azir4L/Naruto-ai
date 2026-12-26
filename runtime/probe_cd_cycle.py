"""
probe_cd_cycle.py —— 直接量「按钮从按下的暗态恢复到亮态」的秒数 = 真实 CD

技能按钮就绪时饱和度很高（skill1 ~100+，skill3 ~127），冷却中降到底（~40）。
所以：等到亮 → 按下 → 一直采样到重新变亮，这段时间就是真实 CD。

    py probe_cd_cycle.py --act 10 --trials 3
    py probe_cd_cycle.py --act 12 --trials 2
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nrtnet import ActClient, CapClient
import nrt_actions as A
import nrt_obs

# 每个按钮「亮态」的饱和度下限（实测：skill1≈105 / skill2≈62 / skill3≈127）
BRIGHT = {"skill1": 80.0, "skill2": 50.0, "skill3": 100.0, "attack": 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=A.SKILL1)
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--max-wait", type=float, default=30.0)
    a = ap.parse_args()

    name = A.name_of(a.act)
    btn = A.BTN_NAME_OF[a.act]
    lo = BRIGHT.get(btn, 80.0)
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}  {name} btn={btn} bright>={lo}")

    act.send("act1 8")

    def wait_bright(timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            _, fr = cap.next_frame()
            sat, grey, _ = ex.btn_features(fr, btn)
            if sat is not None and sat >= lo:
                return time.time() - t0
        return None

    results = []
    for k in range(a.trials):
        w0 = wait_bright(a.max_wait)
        if w0 is None:
            print(f"trial{k}: 等不到亮态，放弃")
            break
        print(f"trial{k}: 亮态就绪（等了 {w0:.2f}s），按下 {name}")
        act.send(f"act1 {a.act}")
        t_press = time.time()
        dur = None
        while time.time() - t_press < a.max_wait:
            _, fr = cap.next_frame()
            sat, grey, _ = ex.btn_features(fr, btn)
            ch = ex.chakra_self(fr)
            if sat is not None and sat >= lo and time.time() - t_press > 1.0:
                dur = time.time() - t_press
                print(f"  恢复亮态 @ {dur:.2f}s   chakra={ch:.3f}")
                break
        if dur is None:
            print("  超时未恢复")
            break
        results.append(round(dur, 2))
        time.sleep(0.5)

    if results:
        print(f"\n{name} CD 实测: {results}   中位数={float(np.median(results)):.2f}s")
    print(f"(能量条当前: {ex.chakra_self(cap.next_frame()[1]):.3f})")


if __name__ == "__main__":
    main()
