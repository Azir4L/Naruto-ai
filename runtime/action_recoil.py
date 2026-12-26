# -*- coding: utf-8 -*-
"""action_recoil —— 量每个动作**把我方推走多远**（自身位移），这是采集链路审计的第 6 个 bug。

## 为什么这件事必须测
2026-11-05 的校准实验里出现了一个此前没人注意的现象：
```
召唤后 cal = [-3.060 -0.810 -0.860]     # 敌人就在这
打一次 skill1 之后 self = [-7.706 ...]  # 我方自己跑了 4.65 身位
```
如果 skill1 出手会把我方推走 4.6 身位，那么「贴身 → 放技能」这套逻辑必然断链：
第一击命中，第二击就已在 4.6 外（skill1 射程只有 1.8）。采集到的数据里命中率低、
`H(action|state)` 信息量低，很可能有相当一部分源自这个几何事实，而不是策略本身差。

## 方法（每动作独立、可重复）
复位 → 走到场地中央 → 记录 self0 → 只发一个动作（不按方向键）→ 等 1.2 s
→ 记录 self1 → 自身位移 = |self1 − self0|（含 x/y/z 全部，另外单列 x 分量）

用法：
  py action_recoil.py                 # 测 9 个常用动作
  py action_recoil.py --acts 9,10,11
  py action_recoil.py --reps 2
"""
import argparse
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R

SQ2 = math.sqrt(2.0)

# idx -> 名字（与 runtime/nrt_actions.py 的 22 维契约一致）
NAME = {
    0: "move_N", 1: "move_NE", 2: "move_E", 3: "move_SE",
    4: "move_S", 5: "move_SW", 6: "move_W", 7: "move_NW",
    8: "still", 9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
    13: "substitute", 14: "extra", 15: "summon", 16: "scroll",
    17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
}
DEFAULT = [9, 10, 11, 12, 14, 16, 17, 18, 19, 20, 21]


def gd(p, q):
    du = p[0] - q[0]
    dv = (p[1] + p[2]) / SQ2 - (q[1] + q[2]) / SQ2
    return math.sqrt(du * du + dv * dv)


def center(act):
    """粗略回中：反复朝 u=0 走，直到 |x| < 2。"""
    for _ in range(6):
        s = PM.read()["self"]
        if abs(s[0]) < 2.0:
            return s
        PR.move(act, 2 if s[0] < 0 else 6, 0.9)
        time.sleep(0.2)
    return PM.read()["self"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default=",".join(str(i) for i in DEFAULT))
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--hold", type=float, default=1.3, help="动作后等待秒数")
    a = ap.parse_args()
    acts = [int(x) for x in a.acts.split(",") if x.strip()]

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[recoil] pid=%s" % rd.pid())
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    rows = []
    for rep in range(a.reps):
        if a.reps > 1:
            print("--- rep %d ---" % (rep + 1))
        for idx in acts:
            R.tap(1024, 88, wait=1.6)          # 复位：敌人回出生点，我方不动
            time.sleep(0.5)
            s0 = center(act)
            time.sleep(0.25)
            s0b = PM.read()["self"]
            act.send("act1 %d" % idx)
            time.sleep(a.hold)
            s1 = PM.read()["self"]
            d3 = float(np.linalg.norm(np.array(s1) - np.array(s0b)))
            dx = s1[0] - s0b[0]
            dh = (s1[1] + s1[2]) / SQ2 - (s0b[1] + s0b[2]) / SQ2
            moved = gd(s1, s0b)
            rows.append((idx, d3, dx, dh, moved))
            print("  %-11s(%-2d)  三维 %.2f  Δx %+6.2f  Δv %+6.2f  地面 %.2f"
                  % (NAME.get(idx, "?"), idx, d3, dx, dh, moved))
            time.sleep(0.15)

    print("\n[recoil] 按地面位移排序（>=1.0 的就是「会把自己推走」的动作）：")
    for idx, d3, dx, dh, moved in sorted(rows, key=lambda r: -r[4]):
        flag = "  ★ 会跑位" if moved >= 1.0 else ""
        print("  %-11s 地面 %5.2f  Δx %+6.2f  Δv %+6.2f%s"
              % (NAME.get(idx, str(idx)), moved, dx, dh, flag))

    big = [r for r in rows if r[4] >= 1.0]
    if big:
        print("\n[recoil] 结论：%d/%d 个动作会把我方推走 ≥1.0 身位。"
              % (len(big), len(rows)))
        print("         这些动作之后必须重新接近，否则后续技能全部超出射程。")


if __name__ == "__main__":
    main()
