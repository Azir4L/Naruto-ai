# -*- coding: utf-8 -*-
"""pos_opp17 —— 结构签名地址 + 召唤 + **缓存证人**，三者同时观测。

核心动机：此前所有「召唤后位移」实验都有一个未被排除的失败模式 ——
召唤根本没生效（点击落空），于是「候选没动」被误判成「候选是假的」。

本脚本同时读三类东西：
  W1 缓存证人：已知的召唤落点缓存（x 会跟着我方位置走）—— 它变了才说明召唤真的发生
  W2 血量证人：hit_ok() 用 hp_opp 下降确认「敌人确实被移到身边并被技能打到」
  W3 结构地址：`find_matrix_pos()` 命中的 TRS 4x4 位置（不看数值，只看矩阵形状）

如果 W1/W2 都亮而 W3 全不动，就可以**断定**：结构签名地址里没有敌人 Transform。

用法：
  py pos_opp17.py            # 实跑
  py pos_opp17.py --no-summon
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import htable
import nrtread
import panel as P
import pos_rebuild as PR
import relaunch as R
from pos_opp16 import find_matrix_pos

MODELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
WITNESS = [0x76e677e9b1e0, 0x76e677e9cff0, 0x76e677e9c810, 0x76e677e9cfa0]


def rd3(rd, a):
    return np.array(rd.read_f32([a, a + 4, a + 8]), dtype=np.float32)


def collect_addrs():
    out = set()
    for fn in ("opp_walk15.npz", "opp_walk.npz"):
        p = os.path.join(MODELS, fn)
        if not os.path.exists(p):
            continue
        d = np.load(p)
        n = int(d["nseg"][0])
        for k in range(n):
            lo = int(d["lo_%d" % k][0])
            A = d["A_%d" % k]
            B = d["B_%d" % k]
            try:
                common = np.intersect1d(find_matrix_pos(A), find_matrix_pos(B))
            except Exception:
                continue
            for j in common:
                out.add(lo + int(j) * 4)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-summon", action="store_true")
    a = ap.parse_args()

    addrs = collect_addrs()
    print("[opp17] 结构签名地址 %d 个" % len(addrs))
    rd = nrtread.open_reader()
    print("[opp17] pid=%s" % rd.pid())

    R.tap(1024, 88, wait=1.8)
    time.sleep(1.0)
    P.set_switch(P.SW_ENEMY_ATK, False)
    act = PR.act_client()

    w0 = [rd3(rd, c) for c in WITNESS]
    print("[opp17] 证人(前) %s" % [list(np.round(x, 2)) for x in w0])
    hp0 = htable.read_pair()
    print("[opp17] 血量 %s" % (np.round(hp0[:2], 3),))

    base = np.array([rd.read_f32([x, x + 4, x + 8]) for x in addrs], dtype=np.float64)

    if a.no_summon:
        print("[opp17] --no-summon，只做静置对照")
        time.sleep(1.5)
    else:
        P.summon_enemy()
        time.sleep(1.3)
        # W2：打一下确认敌人就在身边
        for t in range(3):
            act.send("act1 10")
            time.sleep(1.2)
            hp1 = htable.read_pair()
            if hp1[1] < hp0[1] - 0.002:
                print("[opp17] 命中确认 hp_opp %.3f -> %.3f" % (hp0[1], hp1[1]))
                break
            P.summon_enemy()
            time.sleep(1.2)
        else:
            print("!! 三次都没打中，敌人可能不在身边")

    w1 = [rd3(rd, c) for c in WITNESS]
    print("[opp17] 证人(后) %s" % [list(np.round(x, 2)) for x in w1])
    moved_w = [float(np.linalg.norm(w1[i] - w0[i])) for i in range(len(WITNESS))]
    print("[opp17] 证人位移 %s → 召唤%s生效" %
          ([round(x, 2) for x in moved_w], "已" if max(moved_w) > 0.3 else "【未】"))

    now = np.array([rd.read_f32([x, x + 4, x + 8]) for x in addrs], dtype=np.float64)
    mv = np.linalg.norm(now - base, axis=1)
    fin = np.isfinite(mv)
    print("[opp17] 结构地址里位移 >0.3 的：%d / %d" % (int((fin & (mv > 0.3)).sum()), addrs.__len__()))
    order = np.argsort(-np.where(fin, mv, -1))
    for i in order[:15]:
        if not fin[i] or mv[i] < 0.05:
            break
        print("    0x%x %s -> %s 移%.2f" %
              (addrs[i], np.round(base[i], 2), np.round(now[i], 2), mv[i]))


if __name__ == "__main__":
    main()
