"""
probe_cd_dense.py —— 贴身密集按键测真实 CD（保持在攻击距离内）

教训：技能打不到多半是**距离**问题（dist>0.5 全 miss，dist<0.3 全 hit），
不是冷却。所以测 CD 必须一直贴着对手。

做法：每轮先走近（若 dist>0.32 就朝对手方向走），再按技能，采样 gap 内的 hp_opp
最低值。连续 HIT 的最短间隔就是 CD 上界。

    py probe_cd_dense.py --act 10 --gap 0.4 --rounds 14
    py probe_cd_dense.py --act 12 --gap 1.0 --rounds 16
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

NEAR = 0.32


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=A.SKILL1)
    ap.add_argument("--gap", type=float, default=0.4)
    ap.add_argument("--rounds", type=int, default=14)
    ap.add_argument("--dmg-eps", type=float, default=0.003)
    a = ap.parse_args()

    name = A.name_of(a.act)
    act = ActClient()
    cap = CapClient()
    w, h, c = cap.read_header()
    ex = nrt_obs.StateExtractor(w, h)
    print(f"cap {w}x{h}  {name} gap={a.gap}s rounds={a.rounds}")

    hits = []
    for k in range(a.rounds):
        # 接近：最多试 6 次，每次朝对手走 0.2s
        for _ in range(6):
            _, fr = cap.next_frame()
            st = ex.state(fr)
            d = st.get("dist")
            if d is not None and d <= NEAR:
                break
            face = st.get("facing")
            act.send(f"act1 {2 if (face is None or face >= 0) else 6}")
            time.sleep(0.2)
            act.send("act1 8")
            time.sleep(0.05)

        _, fr = cap.next_frame()
        hp_s, hp_o = ex.hp(fr)
        _, fr = cap.next_frame()
        st = ex.state(fr)
        d0 = st.get("dist")
        ch0 = ex.chakra_self(fr)

        act.send(f"act1 {a.act}")
        t_press = time.time()
        hp_min = hp_o
        while time.time() - t_press < a.gap:
            _, fr = cap.next_frame()
            _, o = ex.hp(fr)
            hp_min = min(hp_min, o)

        dmg = hp_o - hp_min
        hit = dmg > a.dmg_eps
        if hit:
            hits.append(round(k * a.gap, 2))
        print(f"  k={k:2d} t={k*a.gap:5.2f}  dist={d0}  ch={ch0:.2f}  "
              f"dmg={dmg:+.4f} {'HIT' if hit else 'miss'}")

    print(f"\n命中时刻(相对): {hits}")
    if len(hits) >= 3:
        gaps = [round(hits[i + 1] - hits[i], 2) for i in range(len(hits) - 1)]
        print(f"相邻命中间隔: {gaps}")
        print(f"→ {name} 的最小可用间隔（≈CD）: {min(gaps)}s")
    elif hits:
        print(f"→ 命中 {len(hits)} 次，间隔 ≥ {a.gap}s（步长太大或距离不够）")
    else:
        print("→ 一次都没打中，检查距离/对手无敌")


if __name__ == "__main__":
    main()
