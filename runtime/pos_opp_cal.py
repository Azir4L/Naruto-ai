# -*- coding: utf-8 -*-
"""pos_opp_cal.py —— 用「召唤校准」拿到敌方位置的**连续真值**，验证它能预测命中边界。

思路（为什么不需要敌方内存地址）：
  训练场的对手是**静止木桩**，只有「改变敌人位置」会移动它；一旦召唤把它放到我方
  身边，它就定在那里不动。于是我方在召唤那一刻的位置 `cal` 就是敌方位置的**等价锚点**：
      opp_pos  ≡  cal（误差 ≈ 0.06 身位，2026-11-04 两次实测 dx=0、dy=±0.135、dz=∓0.05）
      dist(t)  =  ground_dist(self(t), cal)
  只要不再召唤，这个式子全程成立，且**可以独立验证**：
  技能命中当且仅当 dist <= 射程（skill1 半峰曲线独立测出边界 = 1.8）。

验证流程：召唤 → cal = self → 攻击确认命中 → 每次退开一小段再攻击
          → 打印 (预测 dist, 实测命中) → 边界应落在 1.8 附近且无交叉。

用法：py pos_opp_cal.py [--n 10] [--step 0.5]
"""
import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import htable
import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R

SQ2 = math.sqrt(2.0)
RANGE1 = 1.8


def gd(p, q):
    du = p[0] - q[0]
    dv = (p[1] + p[2]) / SQ2 - (q[1] + q[2]) / SQ2
    return math.sqrt(du * du + dv * dv)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--step", type=float, default=0.5, help="每次退开的秒数")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[cal] pid=%s" % rd.pid())
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)

    R.tap(1024, 88, wait=1.8)
    time.sleep(1.0)

    # 回到相对居中，避免一开始就贴墙
    PR.move(act, 6, 2.0)
    time.sleep(0.3)

    P.summon_enemy()
    time.sleep(1.0)
    cal = PM.read()["self"]
    print("[cal] 召唤锚点 cal = [%.3f %.3f %.3f]" % cal)

    hp0 = htable.read_pair()[1]
    act.send("act1 10")
    time.sleep(1.3)
    hp1 = htable.read_pair()[1]
    if hp1 >= hp0 - 0.002:
        print("!! 召唤后第一击没中，锚点不成立（敌人可能不在身边）")
        return
    print("[cal] 校准命中确认 hp_opp %.4f -> %.4f" % (hp0, hp1))

    rows = []
    for i in range(a.n):
        s = PM.read()["self"]
        pred = gd(s, cal)
        h0 = htable.read_pair()[1]
        act.send("act1 10")
        time.sleep(1.3)
        h1 = htable.read_pair()[1]
        hit = h1 < h0 - 0.002
        rows.append((pred, hit))
        print("  #%d self=[%7.3f %7.3f %7.3f] 预测dist=%.3f  %s  hp %.4f->%.4f"
              % (i, s[0], s[1], s[2], pred, "HIT " if hit else "miss", h0, h1))
        # 退开：交替 A / S 方向，避免一直贴墙
        d = 6 if i % 2 == 0 else 4
        PR.move(act, d, a.step)
        time.sleep(0.25)

    hit_d = [r[0] for r in rows if r[1]]
    miss_d = [r[0] for r in rows if not r[1]]
    print("\n[cal] 命中 dist: %s" % ([round(x, 2) for x in sorted(hit_d)] or "无"))
    print("[cal] 未中 dist: %s" % ([round(x, 2) for x in sorted(miss_d)] or "无"))
    if hit_d and miss_d:
        sep = min(miss_d) - max(hit_d)
        print("[cal] 分离度 %.3f → %s" %
              (sep, "锚点成立，命中边界干净（可用作距离真值）" if sep > 0
               else "有交叉，锚点漂移（敌人可能被击退）"))
        if sep <= 0:
            print("[cal] 交叉示例: %s" %
                  [(round(p, 2), h) for p, h in rows])
    elif not miss_d:
        print("[cal] 全程命中 —— 需要退更远才能看到边界（加大 --step）")
    else:
        print("[cal] 全程未中 —— 锚点可能一开始就失效")


if __name__ == "__main__":
    main()
