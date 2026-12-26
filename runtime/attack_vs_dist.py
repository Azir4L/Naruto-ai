# -*- coding: utf-8 -*-
"""平A 16 连的命中率 vs 起手距离 —— 验证「重合就打空」（用户 m41738）。

## 动机

`autoplay.run()` 每局开局与每次 `_reset_hook()` 都调 `panel.summon_enemy()`
（「改变敌人位置」），而它把对手传送到**自己脚下**（实测 dist 0.0866）。
用户 m41738 指出这种重合下平A 根本打不到。
如果成立，那绝大多数采集局都是「开局先贴脸重合 → 前几拍全瞎打」。

## 做法

不召唤，只用「短按复位（敌人回满血回初始位，我方不动）+ 走过去/退开」到目标距离，
然后打 16 连，记录伤害事件。

距离档：0.1（重合）/ 0.5 / 0.9 / 1.3 / 1.8 / 2.4
每档 3 次。距离靠**同一条轴上朝敌人/背敌人走**再 `act1 8` 停住 —— 不用召唤。
"""
import json
import io
import time

import nrtnet as NET
import panel as P
import htable as HT
import relaunch as R
import pos_live as PL

ACT = NET.ActClient()
EV_MIN = 0.005
BANDS = [0.10, 0.50, 0.90, 1.30, 1.80, 2.40]


def hp():
    try:
        return HT.read_pair()[1]
    except Exception:
        return None


def settle(timeout=8.0, need=1.2):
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


def goto(target, tol=0.18, timeout=10.0):
    """靠朝敌人/背敌人走把 dist 调到 target ± tol。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = PL.read()
        d, me, op = st.get("dist"), st.get("self"), st.get("opp")
        if d is not None and abs(d - target) <= tol:
            break
        if not me or not op:
            break
        dx = op[0] - me[0]
        toward = 2 if dx >= 0 else 6
        away = (toward + 4) % 8
        if d is None:
            ACT.send("act1 %d" % toward)
        elif d > target:
            ACT.send("act1 %d" % toward)
        else:
            ACT.send("act1 %d" % away)
        time.sleep(0.10)
    ACT.send("act1 8")
    time.sleep(0.22)
    return PL.read().get("dist")


def face():
    st = PL.read()
    me, op = st.get("self"), st.get("opp")
    if not me or not op:
        return -1
    f = 2 if op[0] >= me[0] else 6
    ACT.send("act1 %d" % f)
    time.sleep(0.16)
    ACT.send("act1 8")
    time.sleep(0.10)
    return f


def attack16():
    for _ in range(16):
        ACT.send("act1 9")
        time.sleep(0.20)
    ACT.send("act1 8")


def one(target):
    R.tap(1024, 88)          # 敌人回满血 + 回初始位；我方不动
    time.sleep(1.6)
    d = goto(target)
    face()
    settle()
    h0 = hp()
    if h0 is None:
        return None
    t0 = time.time()
    attack16()
    dur = time.time() - t0
    time.sleep(0.7)
    h1 = hp()
    if h1 is None:
        return None
    return {"target": target, "dist": round(d if d is not None else -1, 2),
            "dmg": round(h0 - h1, 4), "dur": round(dur, 2)}


out = {}
try:
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    for tgt in BANDS:
        xs = []
        for _ in range(3):
            r = one(tgt)
            if r:
                xs.append(r)
                print("  target=%.2f 实际=%.2f dmg=%.4f" % (tgt, r["dist"], r["dmg"]))
            time.sleep(0.4)
        out["%.2f" % tgt] = xs
        if xs:
            print("  => target %.2f  平均实际 %.2f  平均伤害 %.4f"
                  % (tgt, sum(x["dist"] for x in xs) / len(xs),
                     sum(x["dmg"] for x in xs) / len(xs)))
    io.open("../models/attack_vs_dist.json", "w", encoding="utf-8").write(
        json.dumps(out, ensure_ascii=False, indent=1))
    print("saved ../models/attack_vs_dist.json")
finally:
    try:
        ACT.close()
    except Exception:
        pass
