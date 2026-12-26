"""
probe_cd_approach.py —— 测技能真实 CD（先靠近再放，排除击飞导致的距离落空）

之前的坑：技能把对手击飞/击退后，后续按下**打不到**，被误判成「在冷却」。
所以每次循环先朝对手方向走一小段（act1 2 = E），再放技能，再结算掉血。

    py probe_cd_approach.py --act 10 --rounds 8 --gap 1.6
    py probe_cd_approach.py --act 12 --rounds 5 --gap 3.0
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
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--gap", type=float, default=1.6, help="每轮总时长")
    ap.add_argument("--approach", type=float, default=0.5, help="靠近时长")
    ap.add_argument("--dmg-eps", type=float, default=0.004)
    a = ap.parse_args()

    name = A.name_of(a.act)
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}  测 {name} (act1 {a.act})  rounds={a.rounds} gap={a.gap}s")

    rows = []
    for k in range(a.rounds):
        # 1) 朝对手方向靠近（对手在右 → E），顺便刷新一下位置
        _, fr = cap.next_frame()
        st = ex.state(fr)
        dist0 = st.get("dist")
        face = st.get("facing")
        move_idx = 2 if (face is None or face >= 0) else 6   # 2=E, 6=W
        act.send(f"act1 {move_idx}")
        time.sleep(a.approach)
        act.send("act1 8")          # 停下（避免走动干扰）
        time.sleep(0.15)

        # 2) 记录放技能前的血量
        _, fr = cap.next_frame()
        hp_s, hp_o = ex.hp(fr)
        ch0 = ex.chakra_self(fr)
        _, fr = cap.next_frame()
        st2 = ex.state(fr)
        d_before = st2.get("dist")

        # 3) 放技能
        act.send(f"act1 {a.act}")
        t_press = time.time()

        # 4) 采样到 gap 结束，取最小 hp_opp
        hp_min = hp_o
        while time.time() - t_press < a.gap:
            _, fr = cap.next_frame()
            _, o = ex.hp(fr)
            if o < hp_min:
                hp_min = o
            time.sleep(0.03)

        dmg = hp_o - hp_min
        _, fr = cap.next_frame()
        ch1 = ex.chakra_self(fr)
        _, fr = cap.next_frame()
        st3 = ex.state(fr)
        rows.append(dict(k=k, hp0=round(hp_o, 4), hp_min=round(hp_min, 4),
                         dmg=round(dmg, 4), hit=bool(dmg > a.dmg_eps),
                         dist_before=d_before, ch0=round(ch0, 3),
                         ch1=round(ch1, 3)))
        print(f"  round{k}: hp {hp_o:.4f}→{hp_min:.4f}  dmg={dmg:+.4f} "
              f"{'HIT' if dmg > a.dmg_eps else 'miss '}  "
              f"dist={d_before}  chakra {ch0:.2f}→{ch1:.2f}")

    hits = [r["k"] for r in rows if r["hit"]]
    print(f"\n命中轮次: {hits}  ({len(hits)}/{len(rows)})")
    total = sum(r["dmg"] for r in rows)
    print(f"总伤害 {total:.4f}")
    if len(hits) >= 2:
        gaps = [(hits[i + 1] - hits[i]) * a.gap for i in range(len(hits) - 1)]
        print(f"命中间隔(秒): {gaps}  → 若为 1 轮，说明 CD ≤ {a.gap}s")


if __name__ == "__main__":
    main()
