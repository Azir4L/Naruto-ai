# -*- coding: utf-8 -*-
"""pos_opp_static —— 验证「复位后敌人恒在出生点 (4.0,-2.0,2.8)」这个假设。

为什么这条路值得走：
  敌方实时 Transform 找了 18 版都没拿到，但**训练场的对手是完全静止的木桩**。
  「改变敌人位置」只在我们主动点它时才移动对手；短按复位把对手送回出生点。
  如果复位后对手坐标恒为 `(4.0, -2.0, 2.8)`（2026-11-04 按值搜到时读到的正是
  `(4.000, -2.009, 2.796)`），那么采集期间 `opp_pos` 就是**已知常量**，
  根本不需要内存地址 —— 只需我方坐标就能算出真实地面距离。

本脚本用**技能命中边界**这个独立真值来验证假设：
  预测 dist = ground_dist(self, (4,-2,2.8))，若假设成立，则 skill1 命中当且仅当
  dist <= 1.8（射程已由 range_stat 半峰曲线独立测出：d<=1.8 命中率 1.0、d>=2.4 为 0）。

流程：复位 → 沿 +x 从远到近走，每步记录 self 与预测 dist，打一次 skill1（血量判命中）
      → 打印 (预测 dist, 是否命中) 表 → 边界应落在 1.8 附近。

用法：py pos_opp_static.py [--n 10]
"""
import argparse
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import htable
import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R

SPAWN = (4.0, -2.0, 2.8)
SQ2 = math.sqrt(2.0)
RANGE1 = 1.8


def gd(p, q):
    """地面距离：横向 Δx 与水平纵深 Δv，剔除高度。"""
    du = p[0] - q[0]
    dv = (p[1] + p[2]) / SQ2 - (q[1] + q[2]) / SQ2
    return math.sqrt(du * du + dv * dv)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[static] pid=%s" % rd.pid())
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)          # 禁止回复：防止木桩回血毁掉血量判命中

    R.tap(1024, 88, wait=1.8)
    time.sleep(1.2)
    # 走到 -x 墙，然后一路向 +x 逼近出生点
    PR.move(act, 6, 6.0)
    time.sleep(0.4)

    rows = []
    for i in range(a.n):
        st = PM.read()
        s, o = st["self"], st["opp"]
        pred = gd(s, SPAWN)
        hp0 = htable.read_pair()[1]
        act.send("act1 10")
        time.sleep(1.25)
        hp1 = htable.read_pair()[1]
        hit = hp1 < hp0 - 0.002
        rows.append((s, pred, hit, hp0, hp1))
        print("  self=[%7.3f %7.3f %7.3f] 预测dist=%.3f (<=%.1f?)  %s   hp %.4f->%.4f"
              % (s[0], s[1], s[2], pred, RANGE1, "HIT " if hit else "miss", hp0, hp1))
        # 向 +x 走一小步（0.45s ≈ 1.5 身位）
        PR.move(act, 2, 0.45)
        time.sleep(0.25)

    print("\n[static] 判读：命中应集中在 dist<=%.1f，未命中应在 dist>%.1f" % (RANGE1, RANGE1))
    hit_d = [r[1] for r in rows if r[2]]
    miss_d = [r[1] for r in rows if not r[2]]
    if hit_d:
        print("  命中档 dist: min %.3f  max %.3f  (n=%d)" % (min(hit_d), max(hit_d), len(hit_d)))
    if miss_d:
        print("  未中档 dist: min %.3f  max %.3f  (n=%d)" % (min(miss_d), max(miss_d), len(miss_d)))
    if hit_d and miss_d:
        sep = min(miss_d) - max(hit_d)
        print("  分离度（最小未中 − 最大命中）= %.3f%s"
              % (sep, "  → 假设成立，边界干净" if sep > 0 else "  → 有交叉，假设有问题"))
        if sep <= 0:
            print("  交叉样本：%s" % [(round(r[1], 2), r[2]) for r in rows])


if __name__ == "__main__":
    main()
