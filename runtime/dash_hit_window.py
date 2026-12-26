# -*- coding: utf-8 -*-
"""dash_hit_window —— 量「冲刺型技能真正能命中的起始距离窗口」。

## 为什么必须量这个
`action_dash_probe3.py` 定论：自位移方向 = **角色朝向**（朝向 E 冲 +4.82，朝向 W 冲 −4.82）。
而朝向由最后一次方向键决定。于是真正的战斗几何是：
    判定发生在冲刺**途中**，所以能命中的距离不是 `range_cal.json` 里的 1.8，
    而是「沿朝向，敌人是否落在 0 ~ 4.82 这条扫过路径上」。

此前所有射程都用「站在原地打」量，把冲刺位移带来的扫掠完全漏掉了 ——
这也解释了为什么采集器里 skill1 的样本命中率只有 30~40%：它是按 1.8 的旧窗口选的
起手距离，可 4.82 的冲刺常常直接把敌人甩到身后。

## 方法（每档独立复位，血量为真值）
对 d in [1,2,3,4,5,6,7]：
    复位（敌人回满血） → 召唤（敌人贴到我身边） → 沿 E 走 d 身位 →
    按 W 0.25s 定朝向（朝敌人） → 记 hp0 → skill1 → 等 1.5s → hp1
命中 = hp1 < hp0 - 0.002。
再用同一档位做「朝反方向冲」的对照（按 E 定朝向再打），应当全部 miss。

用法：py dash_hit_window.py [--act 10] [--ds 1,2,3,4,5,6,7] [--reps 2]
"""
import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R
from htable import read_pair

SQ2 = math.sqrt(2.0)
HUD_RESET = (1024, 88)


def uv(p):
    return p[0], (p[1] + p[2]) / SQ2


def walk_away(act, d):
    """沿 u 走 d 身位（按实际位移收敛，不靠时间猜）。

    ★ 必须双向探测：召唤把敌人放在我某一侧，朝那一侧走会被卡住
    （实测被卡时位移只有 1.26，正好是敌人身位），而场地宽 15.3，
    反方向一定走得开。先试 +x，卡住就改 −x，之后一直走同一个方向。
    """
    u0 = PM.read()["self"][0]
    best_dir, best_gain = 2, 0.0
    for cand in (2, 6):
        PR.move(act, cand, 0.55)
        time.sleep(0.14)
        g = abs(PM.read()["self"][0] - u0)
        if g > best_gain:
            best_gain, best_dir = g, cand
        if g > 0.9:          # 能走开就够了，别再往返
            break
    sign = 1.0 if best_dir == 2 else -1.0
    for _ in range(24):
        u = PM.read()["self"][0]
        rem = (u0 + sign * d) - u
        if abs(rem) <= 0.30:
            break
        PR.move(act, best_dir, min(1.2, max(0.20, abs(rem) / 3.4)))
        time.sleep(0.14)
    return abs(PM.read()["self"][0] - u0)


def trial(act, d, face_enemy=True, act_idx=10, hold=1.5):
    """一次试验：返回 (实测起始距离, hp0, hp1, 是否命中)。

    实测起始距离 = 召唤完成后 self 的 u 与打之前 self 的 u 之差。
    敌人被召唤到「贴着我」的位置后是木桩、不会走，所以这个差就是真实起始距离。
    撞墙时它自然小于目标 d —— 这正是我们要记的数，不该拿目标当标签。

    face_enemy=True 时朝向敌人（冲刺朝敌人扫过去）；
    False 时背对敌人（同样距离、同样动作，只翻转朝向）。这是唯一干净的对照组：
    它把「冲刺扫掠」与「射程本身」分开 —— 若背对也命中，说明跟冲刺无关。
    """
    R.tap(*HUD_RESET, wait=1.5)          # 敌人回满血
    time.sleep(0.5)
    P.summon_enemy()                     # 敌人贴到我身边（此时 dist≈0）
    time.sleep(0.45)
    u_summon = PM.read()["self"][0]
    walk_away(act, d)
    u_now = PM.read()["self"][0]
    real = abs(u_now - u_summon)
    # 敌人留在我出发的那一侧：u_summon 相对 u_now 的符号决定「朝向敌人」是 E 还是 W
    toward = 2 if u_summon > u_now else 6          # 2=E(+u) / 6=W(−u)
    face = toward if face_enemy else (6 if toward == 2 else 2)
    PR.move(act, face, 0.26)
    time.sleep(0.32)
    hs, ho, raw = read_pair()
    act.send("act1 %d" % act_idx)
    time.sleep(hold)
    hs1, ho1, raw1 = read_pair()
    return real, ho, ho1, (ho1 < ho - 0.002)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--ds", default="1,2,3,4,5,6,7")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[dashwin] pid=%s  act1 %d  reps=%d" % (rd.pid(), a.act, a.reps))
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)    # 保持伤害可见（复位会回满，不怕打空）
    P.set_switch(P.SW_INF_FIRE, True)    # 无尽火力：技能不进 CD

    ds = [float(x) for x in a.ds.split(",") if x.strip()]
    table = []
    for d in ds:
        hits = []
        reals = []
        for k in range(a.reps):
            moved, h0, h1, ok = trial(act, d, True, a.act)      # 朝向敌人
            print("  面向 d=%.1f #%d  实测走开 %.2f   hp %.4f -> %.4f   %s"
                  % (d, k, moved, h0, h1, "HIT" if ok else "miss"))
            hits.append(ok)
            reals.append(moved)
        # 对照：同样距离、同样动作，只翻转朝向
        movedb, h0b, h1b, okb = trial(act, d, False, a.act)
        print("  背向 d=%.1f     实测走开 %.2f   hp %.4f -> %.4f   %s（对照，应为 miss）"
              % (d, movedb, h0b, h1b, "HIT" if okb else "miss"))
        table.append((sum(reals) / float(len(reals)), sum(hits) / float(a.reps), okb))

    print("\n[dashwin] 汇总（skill%d）" % a.act)
    print("  实测距离   面向命中率   背向是否命中")
    for d, rate, okb in table:
        print("  %6.2f      %5.0f%%        %s" % (d, rate * 100, "HIT(与冲刺无关)" if okb else "miss(靠冲刺)"))
    good = [d for d, rate, _ in table if rate >= 0.5]
    bad = [d for d, rate, _ in table if rate < 0.5]
    if good:
        print("\n  有效命中窗口: %.2f ~ %.2f 身位" % (min(good), max(good)))
    if bad:
        print("  超出窗口（miss）: %.2f ~ %.2f 身位" % (min(bad), max(bad)))


if __name__ == "__main__":
    main()
