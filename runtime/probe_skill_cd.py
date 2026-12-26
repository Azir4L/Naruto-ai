"""
probe_skill_cd.py —— 用「对手掉血」判定技能是否真的放出来，从而测真实 CD

之前的错误：拿按钮的 grey/sat 当判据，但那只反映按钮的视觉状态（前摇动画一结束
就恢复），不代表技能可用。真正可靠的信号是 **hp_opp 有没有掉** —— 这个已经在
nrt_state / nrt_obs 里标定过（0.9763 → 0.8534 → 0.7522 准确跟踪）。

做法：t=0 按一次技能，之后每隔 step 秒再按一次；每帧采样 hp_opp，记录每次
「按下 → 下一次按下之间」hp_opp 是否下降。第一次不掉血的按下 = 还在 CD。

    py probe_skill_cd.py --act 10 --seconds 16 --step 0.8
    py probe_skill_cd.py --act 12 --seconds 20 --step 1.0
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
    ap.add_argument("--seconds", type=float, default=18.0)
    ap.add_argument("--step", type=float, default=0.8)
    ap.add_argument("--dmg-eps", type=float, default=0.004,
                    help="hp_opp 掉多少算一次命中")
    a = ap.parse_args()

    name = A.name_of(a.act)
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}  probe {name} (act1 {a.act}) step={a.step}s")


    act.send("act1 8")
    time.sleep(0.6)

    t0 = time.time()
    next_press = 0.0
    presses = []          # [(t, hp_before)]
    hp_prev = None
    hits = []             # [(t_press, dmg)]
    pending = None        # (t_press, hp_at_press)
    trace = []

    while True:
        now = time.time() - t0
        if now > a.seconds:
            break
        if now >= next_press:
            act.send(f"act1 {a.act}")
            if pending is not None:
                # 上一段结算
                dmg = pending[1] - (hp_prev if hp_prev is not None else pending[1])
                hits.append((round(pending[0], 2), round(dmg, 4)))
            pending = (now, hp_prev if hp_prev is not None else 1.0)
            next_press = now + a.step

        ts, fr = cap.next_frame()
        hp_s, hp_o = ex.hp(fr)
        ch = ex.chakra_self(fr)
        hp_prev = hp_o
        trace.append((round(time.time() - t0, 2), round(hp_o, 4), round(ch, 3)))

    # 收尾结算
    if pending is not None:
        dmg = pending[1] - (hp_prev if hp_prev is not None else pending[1])
        hits.append((round(pending[0], 2), round(dmg, 4)))

    print("\n t     hp_opp  chakra")
    step = max(1, len(trace) // 40)
    for t, hp_o, ch in trace[::step]:
        bar = "#" * int(hp_o * 50)
        print(f"{t:6.2f}  {hp_o:.4f} {ch:5.3f}  {bar}")

    print("\n== 每次按下的掉血 ==")
    fired = []
    for t, dmg in hits:
        ok = dmg > a.dmg_eps
        if ok:
            fired.append(t)
        print(f"  t={t:5.2f}  dmg={dmg:+.4f}  {'FIRED' if ok else 'no-damage'}")
    if len(fired) >= 2:
        gaps = [round(fired[i + 1] - fired[i], 2) for i in range(len(fired) - 1)]
        print(f"\n成功触发时刻: {fired}")
        print(f"间隔: {gaps}  → {name} 实际 CD ≈ {min(gaps)}s")
    else:
        print(f"\n只触发 {len(fired)} 次；可能目标在无敌/复活，或步长比 CD 大")


if __name__ == "__main__":
    main()
