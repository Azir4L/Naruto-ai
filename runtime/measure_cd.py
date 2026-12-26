"""
measure_cd.py —— 一次性离线标定各技能真实冷却时长

思路：按下技能后，按钮上会出现黄色倒计时数字（或灰雾）。脚本按 0.25s 采样该按钮的
yellow / grey / sat 三个特征，画出时间序列，黄色消失（且灰雾回落）的时刻就是 CD 结束。

这是「一次性标定」，不是逐帧判据 —— 标定结果写进 nrt_actions.CD，运行时只用本地计时器。

用法：
    py measure_cd.py                 # 依次测 skill1/skill2/skill3
    py measure_cd.py --only 10       # 只测动作索引 10
    py measure_cd.py --seconds 18
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nrtnet import ActClient, CapClient
import nrt_actions as A
import nrt_obs


def features(fr, ex, name):
    """返回 (yellow, grey, sat)，复用 nrt_obs 的特征实现。"""
    sat, grey, yellow = ex.btn_features(fr, name)
    return yellow, grey, sat


def measure(act, cap, ex, action, seconds):
    name = A.name_of(action)
    btn = A.BTN_NAME_OF.get(action)
    print(f"\n=== {name} (act1 {action}) 按钮={btn} 采样 {seconds}s ===")
    act.send(f"act1 {action}")
    t0 = time.time()
    rows = []
    while time.time() - t0 < seconds:
        ts, fr = cap.next_frame()
        y, g, s = features(fr, ex, btn)
        rows.append((round(time.time() - t0, 2), float(y), float(g), float(s)))

    # 打印压缩折线：每 0.5s 取一行
    prev = None
    for t, y, g, s in rows:
        if prev is None or t - prev >= 0.5:
            bar = "#" * int(min(60, y * 300))
            print(f"  t={t:5.2f}  yellow={y:.4f}  grey={g:.3f}  sat={s:6.2f}  {bar}")
            prev = t

    ys = np.array([r[1] for r in rows])
    ts = np.array([r[0] for r in rows])
    # 黄色出现过多少秒；最后一个 yellow>0.01 的时刻
    hot = ts[ys > 0.01]
    dur = float(hot.max()) if len(hot) else 0.0
    return dict(action=action, name=name, btn=btn, yellow_secs=round(dur, 2),
                yellow_max=round(float(ys.max()), 4),
                grey_max=round(float(max(r[2] for r in rows)), 3),
                n=len(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int, default=None)
    ap.add_argument("--seconds", type=float, default=18.0)
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "models", "cd_measured.json"))
    a = ap.parse_args()

    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}x{c}")

    targets = [a.only] if a.only is not None else [A.SKILL1, A.SKILL2, A.SKILL3]
    out = []
    for act_idx in targets:
        out.append(measure(act, cap, ex, act_idx, a.seconds))
        act.send("act1 8")
        time.sleep(1.0)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\n" + json.dumps(out, ensure_ascii=False, indent=2))
    print(f"saved -> {a.out}")


if __name__ == "__main__":
    main()
