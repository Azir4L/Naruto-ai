"""
probe_cd_quick.py —— 用「重复按键是否产生新特征跌落」判定真实 CD

原理：技能真正生效的瞬间，按钮特征会突变（sat 掉、grey 涨）。若在 CD 内按，
特征维持原状（无新跌落）。所以按 t=0 触发一次，之后每隔 step 秒再按一次，
第一次「按了没变化」的时刻就说明还在 CD，第一次「按了又跌」就说明 CD 已好。

    py probe_cd_quick.py --act 10 --seconds 14 --step 1.0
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=A.SKILL1)
    ap.add_argument("--seconds", type=float, default=14.0)
    ap.add_argument("--step", type=float, default=1.0)
    a = ap.parse_args()

    name = A.name_of(a.act)
    btn = A.BTN_NAME_OF[a.act]
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}  probe {name} act1 {a.act} btn={btn} step={a.step}s")

    act.send("act1 8")
    time.sleep(1.0)

    t0 = time.time()
    next_press = 0.0
    rows = []
    while True:
        now = time.time() - t0
        if now > a.seconds:
            break
        pressed = False
        if now >= next_press:
            act.send(f"act1 {a.act}")
            pressed = True
            next_press = now + a.step
        ts, fr = cap.next_frame()
        sat, grey, yellow = ex.btn_features(fr, btn)
        ch = ex.chakra_self(fr)
        rows.append((round(time.time() - t0, 2), pressed, float(sat or 0),
                     float(grey or 0), float(ch)))

    # 打印
    print("\n t     press  sat     grey    chakra")
    for t, p, s, g, ch in rows:
        print(f"{t:6.2f}  {'PRESS' if p else '     '} {s:7.2f} {g:6.3f} {ch:6.3f}")

    # 判定：按完下一采样点的 sat 相对上一次采样跌了多少
    print("\n== 每次按键的即时变化（sat 跌落 / grey 上升）==")
    events = []
    for i, (t, p, s, g, ch) in enumerate(rows):
        if not p or i == 0:
            continue
        ps, pg = rows[i - 1][2], rows[i - 1][3]
        ds = s - ps
        dg = g - pg
        hit = ds < -3.0 or dg > 0.06
        events.append((t, round(ds, 2), round(dg, 3), hit))
        print(f"  t={t:5.2f}  d_sat={ds:7.2f}  d_grey={dg:6.3f}  "
              f"{'FIRED' if hit else 'no-change'}")

    fires = [e[0] for e in events if e[3]]
    if len(fires) >= 2:
        gaps = [round(fires[i + 1] - fires[i], 2) for i in range(len(fires) - 1)]
        print(f"\n两次成功触发之间的间隔: {gaps}")
        print(f"→ {name} 的实际 CD ≈ {gaps[0]} s")
    else:
        print(f"\n只检测到 {len(fires)} 次触发，提高 --seconds 或换 --step")


if __name__ == "__main__":
    main()
