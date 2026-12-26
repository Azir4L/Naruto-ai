# -*- coding: utf-8 -*-
"""连招掉招率 + 「摇杆朝向会不会让平A 打空」—— 按用户 m41738 的纠正重做。

## 用户 m41738 的原话（本版的设计依据）

「你使用改变敌人位置使敌人和你身位重合后，再反拉摇杆平a，导致根本没a到」

## 上一版被这条纠正揭穿的两个错误

1. **用「改变敌人位置」做前置**。它把对手传送到**自己脚下**（实测 dist 0.0866），
   两个角色模型完全重叠。重合状态下「朝敌人」这个方向根本没有定义
   （dx 是随机噪声），`act1 <dir>` 发出的方向键于是可能把角色**转向背面**，
   平A 就朝空气挥 —— 这正是 m41738 观察到的现象。
   而且历史结论早就写过「普攻单点 0 伤害（即使贴脸）」，我把「贴脸」
   当成了最佳条件，方向正好相反。

2. **`walk_to_band()` 在重合状态下永远退不开**。起点 dist 实测全是 0.09，
   因为 `dx = op[0]-me[0]` 在重合时是噪声，方向键一左一右来回抖。

## 本版的做法

- **完全不用 `summon_enemy()`**。只用短按复位 `R.tap(1024,88)`
  （敌人回满血 + 回初始位，我方位置不动），然后**朝敌人走过去**，
  每拍读 dist，进入 `[1.00, 1.35]` 立刻停。
- **停稳后重新算朝向**：`act1 8` 松摇杆 → 读一次 self/opp → 发一次朝敌人
  的方向键 → `act1 8`。这样进入连招时朝向是确定的。
- 三种摇杆处理做对照（这才是你指出的那个变量）：
    `nohold`     连按期间**完全不碰摇杆**（autoplay 现在的默认行为）
    `toward`     连按期间一直拉着**朝敌人**
    `away`       连按期间一直拉着**反方向**（你说的「反拉摇杆」）
- 每 0.05 s 记录 `(t, hopp, hp_o, dist)`：既判掉招，也能看到连招中距离怎么变。
- 基线取 **p10** 而不是中位数 —— 木桩迪达拉骑鸟待机时 hopp 在 0.07↔0.49 之间
  周期起伏，中位数会落在 0.49，把「浮空」当成了地面。

判据：**掉招 = `hopp − base >= 0.60` 之后又回落到 `<= 0.12`**（落地 = 起身无敌，
后续攻击全空）。伤害事件用 `Δhp >= 0.005` 过滤掉 0.0004 的噪声底。
"""
import json
import io
import statistics
import threading
import time

import nrtnet as NET
import panel as P
import htable as HT
import relaunch as R
import pos_live as PL

ACT = None
POLL = 0.05
LO, HI = 1.00, 1.35
AIR_RISE = 0.60
GROUND = 0.12
EV_MIN = 0.005
WARM = 0.9          # 预热采样时长（取基线）


def hp():
    try:
        return HT.read_pair()[1]
    except Exception:
        return None


def settle(timeout=8.0, need=1.2):
    """等血量连续 need 秒不变 —— 保证上一动作的尾段伤害已经落完。"""
    t0 = time.time()
    last, t_same = None, time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.10)
        h = hp()
        if h is None:
            continue
        if last is None or abs(h - last) > 1e-6:
            last, t_same = h, time.time()
        elif time.time() - t_same >= need:
            return True
    return False


def dist_now():
    return PL.read().get("dist")


def walk_into_band(lo=LO, hi=HI, timeout=9.0):
    """朝敌人走，进入 lo~hi 立刻停。★ 绝不夹 act1 8（会 finger_up 摇杆）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = PL.read()
        d, me, op = st.get("dist"), st.get("self"), st.get("opp")
        if d is not None and lo <= d <= hi:
            break
        if not me or not op:
            break
        dx = op[0] - me[0]
        if d is None or d > hi:
            ACT.send("act1 %d" % (2 if dx > 0 else 6))
        else:
            ACT.send("act1 %d" % (6 if dx > 0 else 2))
        time.sleep(0.10)
    ACT.send("act1 8")
    time.sleep(0.20)
    return dist_now()


def set_facing():
    """确定朝向：读真实 dx → 发一次方向键 → 松摇杆。返回 (dir, dist)。"""
    st = PL.read()
    me, op = st.get("self"), st.get("opp")
    if not me or not op:
        return -1, None
    d = st.get("dist")
    dx = op[0] - me[0]
    f = 2 if dx >= 0 else 6
    ACT.send("act1 %d" % f)
    time.sleep(0.16)
    ACT.send("act1 8")
    time.sleep(0.12)
    return f, d


def poll(sec, out):
    t0 = time.time()
    while time.time() - t0 < sec:
        st = PL.read()
        out.append((round(time.time() - t0, 2), st.get("hopp"), hp(), st.get("dist")))
        time.sleep(POLL)


def combo(mode, f):
    if mode == "toward" and f >= 0:
        ACT.send("act1 %d" % f)          # 一直拉着朝敌人
    elif mode == "away" and f >= 0:
        ACT.send("act1 %d" % (4 if f == 0 else (0 if f == 4 else (6 if f == 2 else 2))))
    for _ in range(16):
        ACT.send("act1 9")
        time.sleep(0.20)
    ACT.send("act1 8")


def analyse(tr, t_start):
    base_vals = [x[1] for x in tr if x[0] < t_start and x[1] is not None]
    if not base_vals:
        return None
    base = sorted(base_vals)[max(0, int(len(base_vals) * 0.10) - 1)]   # p10
    prev, dmg = None, []
    for t, _h, v, _d in tr:
        if v is None:
            continue
        if prev is not None and prev - v >= EV_MIN and t >= t_start:
            dmg.append((t, round(prev - v, 4)))
        prev = v
    drops, was_air = [], False
    for t, h, _v, _d in tr:
        if h is None or t < t_start:
            continue
        if h - base >= AIR_RISE:
            was_air = True
        elif was_air and h <= GROUND:
            drops.append(t)
            was_air = False
    ds = [x[3] for x in tr if x[0] >= t_start and x[3] is not None]
    peak = max([x[1] for x in tr if x[1] is not None and x[0] >= t_start] or [base])
    return {"base": round(base, 3), "peak": round(peak, 3), "drops": len(drops),
            "drop_t": drops, "dmg": round(sum(x[1] for x in dmg), 4),
            "events": len(dmg),
            "d_min": round(min(ds), 2) if ds else None,
            "d_max": round(max(ds), 2) if ds else None}


def one(mode, reps=3):
    out = []
    for _ in range(reps):
        R.tap(1024, 88)                 # ★ 短按复位：敌人回满血回初始位，我方不动
        time.sleep(1.6)
        d0 = walk_into_band()
        f, d1 = set_facing()
        settle()
        tr, th = [], None
        th = threading.Thread(target=lambda: (time.sleep(WARM), combo(mode, f)))
        th.start()
        poll(WARM + 4.2, tr)
        th.join()
        ACT.send("act1 8")
        a = analyse(tr, WARM)
        if a is None:
            print("  %-7s 基线取不到" % mode)
            continue
        a.update(mode=mode, dist_walk=round(d0 or -1, 2),
                 dist_start=round(d1 or -1, 2), face=f)
        out.append(a)
        print("  %-7s 走位后=%.2f 起手=%.2f 朝向=%d base=%.2f 峰值=%.2f 掉招=%d 伤害=%.4f 次数=%2d dist %.2f~%.2f"
              % (mode, a["dist_walk"], a["dist_start"], f, a["base"], a["peak"],
                 a["drops"], a["dmg"], a["events"], a["d_min"] or -1, a["d_max"] or -1))
        time.sleep(0.4)
    return out


def main():
    global ACT
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    ACT = NET.ActClient()
    res = {}
    try:
        for mode in ("nohold", "toward", "away"):
            res[mode] = one(mode, 3)
            xs = res[mode]
            if xs:
                print("  => %-7s 掉招 %.2f / 伤害 %.4f / 掉血次数 %.1f"
                      % (mode, sum(x["drops"] for x in xs) / len(xs),
                         sum(x["dmg"] for x in xs) / len(xs),
                         sum(x["events"] for x in xs) / len(xs)))
        io.open("../models/combo_drop.json", "w", encoding="utf-8").write(
            json.dumps(res, ensure_ascii=False, indent=1))
        print("saved ../models/combo_drop.json")
    finally:
        try:
            ACT.close()
        except Exception:
            pass


main()
