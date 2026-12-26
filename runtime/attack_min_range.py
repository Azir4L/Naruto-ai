# -*- coding: utf-8 -*-
"""平A 的**最小命中距离** —— 第二版：修正朝向。

## 第一版为什么废掉

第一版 `face()` 只发 `act1 2`（E）或 `act1 6`（W），但对手的偏移主要在
**v 轴**（`v=(y+z)/√2`）。角色面朝 E 而敌人在 N/S 时，平A 直接挥空。
证据就在第一版的原始数据里 —— **同一个距离有时中有时不中**：

```
0.41 → 0.0000      0.41 → 0.1093
0.42 → 0.1010      0.42 → 0.0000
0.45 → 0.0000      0.50 → 0.0000      0.51 → 0.1033
0.54 → 0.0000      0.54 → 0.0000      0.55 → 0.0000
0.73 → 0.1072      0.75 → 0.0000      0.77 → 0.1100
```

如果真是「距离空档」，同一个距离不可能一半中一半不中。
所以第一版的「空档」结论是**朝向噪声造成的假象**，`models/attack_min_range.json`
里的数据只保留了「实际距离 / 伤害」，不要用来画距离-命中曲线。

## 本版做法

1. 朝向改用 `AP.DIR_UV` 的 8 向点积（与 `Expert.dir_toward()` 同一张表），
   并且**在打完第一发之后再校一次朝向**（第一发会推动敌人）。
2. 记录「实际距离」+「朝向点积 `dot`」+ 伤害，这样能把两个因素分开：
   `dot >= 0.92` 的样本才算「朝向正确」。
3. 距离用「朝敌人走 / 背敌人走」调到；重合档（≤0.12）只能用召唤。

判据：只看 `dot >= 0.92` 的样本做距离-命中曲线。
"""
import json
import io
import time

import nrtnet as NET
import panel as P
import htable as HT
import relaunch as R
import pos_live as PL
import field_norm as FN

ACT = NET.ActClient()
TARGETS = [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.90, 1.20]

# 与 autoplay.DIR_UV 同一张表（0=N 2=E 4=S 6=W，奇数是斜向）
DIR_UV = [(0.00, 1.00), (0.85, 0.45), (1.00, 0.00), (0.88, -0.47),
          (0.00, -1.00), (-0.88, -0.46), (-1.00, 0.00), (-0.88, 0.46)]


def hp():
    try:
        return HT.read_pair()[1]
    except Exception:
        return None


def settle(timeout=8.0, need=1.0):
    t0 = time.time()
    last, t_same = None, time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.08)
        h = hp()
        if h is None:
            continue
        if last is None or abs(h - last) > 1e-6:
            last, t_same = h, time.time()
        elif time.time() - t_same >= need:
            return True
    return False


def toward_vec():
    """返回 (方向 0..7 或 8, 点积 dot, 距离 d)。"""
    st = PL.read()
    me, op = st.get("self"), st.get("opp")
    if not me or not op:
        return 8, 0.0, None
    du = op[0] - me[0]
    dv = FN.uv(op)[1] - FN.uv(me)[1]
    L = (du * du + dv * dv) ** 0.5
    if L < 1e-6:
        return 8, 0.0, st.get("dist")
    du, dv = du / L, dv / L
    best, bv = 8, -9e9
    for d, (bu, bvv) in enumerate(DIR_UV):
        dot = du * bu + dv * bvv
        if dot > bv:
            bv, best = dot, d
    return best, round(bv, 3), st.get("dist")


def face():
    """按 8 向真朝向转身，返回 (方向, dot)。"""
    d, dot, _ = toward_vec()
    if d != 8:
        ACT.send("act1 %d" % d)
        time.sleep(0.16)
    ACT.send("act1 8")
    time.sleep(0.10)
    return d, dot


def goto(target, tol=0.05, timeout=9.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d, _dot, dist = toward_vec()
        if dist is not None and abs(dist - target) <= tol:
            break
        if d == 8:
            break
        if dist is None or dist > target:
            ACT.send("act1 %d" % d)
        else:
            ACT.send("act1 %d" % ((d + 4) % 8))
        time.sleep(0.08)
    ACT.send("act1 8")
    time.sleep(0.20)


def one(target):
    R.tap(1024, 88)
    time.sleep(1.5)
    if target <= 0.15:
        P.summon_enemy()
        time.sleep(0.7)
    goto(target)
    face()
    settle()
    h0 = hp()
    if h0 is None:
        return None
    # 起手前再读一次：距离 + 朝向点积（这是本版新加的判别量）
    d_use, dot0, _ = toward_vec()
    if d_use != 8:
        ACT.send("act1 %d" % d_use)
        time.sleep(0.10)
        ACT.send("act1 8")
        time.sleep(0.06)
    dist0 = PL.read().get("dist")
    for k in range(16):
        ACT.send("act1 9")
        time.sleep(0.20)
        if k == 3:
            # 第一段会把敌人推开，中途校一次朝向
            dd, _dd_dot, _ = toward_vec()
            if dd != 8:
                ACT.send("act1 %d" % dd)
                time.sleep(0.10)
    ACT.send("act1 8")
    time.sleep(0.7)
    h1 = hp()
    if h1 is None:
        return None
    return {"target": target,
            "dist": round(dist0 if dist0 is not None else -1, 2),
            "dot": dot0,
            "dmg": round(h0 - h1, 4)}


out = []
try:
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    for tgt in TARGETS:
        xs = []
        for _ in range(4):
            r = one(tgt)
            if r:
                xs.append(r)
                print("  target=%.2f 实际=%.2f dot=%.3f dmg=%.4f"
                      % (tgt, r["dist"], r["dot"], r["dmg"]))
            time.sleep(0.35)
        out.append({"target": tgt, "runs": xs})
        good = [x for x in xs if x["dot"] >= 0.92]
        if good:
            dm = sum(x["dmg"] for x in good) / len(good)
            zero = sum(1 for x in good if x["dmg"] < 0.02)
            print("  => %.2f  朝向正 %d/%d  平均伤害 %.4f  空 %d/%d"
                  % (tgt, len(good), len(xs), dm, zero, len(good)))
        else:
            print("  => %.2f  朝向全部不正（%d 次），本档无效" % (tgt, len(xs)))
    io.open("../models/attack_min_range2.json", "w", encoding="utf-8").write(
        json.dumps(out, ensure_ascii=False, indent=1))
    print("saved ../models/attack_min_range2.json")
finally:
    try:
        ACT.close()
    except Exception:
        pass
