# -*- coding: utf-8 -*-
"""2×2 对照：「身位重合」× 「摇杆怎么拉」 —— 拆开用户 m41738 指出的两个因素。

## 用户原话

「你使用改变敌人位置使敌人和你身位重合后，再反拉摇杆平a，导致根本没a到」

这句话里有两个可以独立变化的因素：
  A. **改变敌人位置**导致的身位重合（实测 dist 0.0866）
  B. **反拉摇杆**（朝敌人反方向按方向键）

上一版 `attack_vs_dist.py` 已经证明「中远距离平A 都好用」
（0.74~2.39 全部 0.09~0.11，只有 0.31~0.33 那档两次 0.0000），
但**没能造出真正的重合**（走不过去）。所以这里用召唤造重合，做 2×2：

```
                 不碰摇杆        反拉摇杆
  重合(summon)    ?               ?
  不重合(1.2)     ?               ?
```

判据：16 连的总伤害（`Δhp >= 0.005` 事件累加）+ 掉血次数。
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
POLL = 0.05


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


def goto(target=1.20, tol=0.20, timeout=10.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = PL.read()
        d, me, op = st.get("dist"), st.get("self"), st.get("opp")
        if d is not None and abs(d - target) <= tol:
            break
        if not me or not op:
            break
        toward = 2 if (op[0] - me[0]) >= 0 else 6
        if d is None or d > target:
            ACT.send("act1 %d" % toward)
        else:
            ACT.send("act1 %d" % ((toward + 4) % 8))
        time.sleep(0.10)
    ACT.send("act1 8")
    time.sleep(0.22)
    return PL.read().get("dist")


def combo(hold=None):
    """hold=None 不碰摇杆；hold=int 一直拉着那个方向。"""
    if hold is not None:
        ACT.send("act1 %d" % hold)
    for _ in range(16):
        ACT.send("act1 9")
        time.sleep(0.20)
    ACT.send("act1 8")


def measure(hold, warm=0.5):
    out = []
    t0 = time.time()
    th = None
    import threading
    th = threading.Thread(target=lambda: (time.sleep(warm), combo(hold)))
    th.start()
    while time.time() - t0 < warm:
        st = PL.read()
        out.append((round(time.time() - t0, 2), st.get("hopp"), hp(), st.get("dist")))
        time.sleep(POLL)
    while th.is_alive() or time.time() - t0 < warm + 4.2:
        st = PL.read()
        out.append((round(time.time() - t0, 2), st.get("hopp"), hp(), st.get("dist")))
        time.sleep(POLL)
        if time.time() - t0 > warm + 4.6:
            break
    th.join()
    ACT.send("act1 8")
    return out, warm


def events(tr, t_start):
    prev, dmg = None, []
    for t, _h, v, _d in tr:
        if v is None:
            continue
        if prev is not None and prev - v >= EV_MIN and t >= t_start:
            dmg.append((t, round(prev - v, 4)))
        prev = v
    ds = [x[3] for x in tr if x[0] >= t_start and x[3] is not None]
    hs = [x[1] for x in tr if x[0] >= t_start and x[1] is not None]
    return {"dmg": round(sum(x[1] for x in dmg), 4), "n": len(dmg),
            "d_min": round(min(ds), 2) if ds else None,
            "d_max": round(max(ds), 2) if ds else None,
            "h_max": round(max(hs), 2) if hs else None}


def one(overlap, mode, reps=3):
    out = []
    for _ in range(reps):
        R.tap(1024, 88)
        time.sleep(1.6)
        if overlap:
            P.summon_enemy()          # 重合（dist ≈ 0.09）
            time.sleep(0.8)
            d0 = PL.read().get("dist")
            hold = None if mode == "nohold" else 6
        else:
            d0 = goto(1.20)
            st = PL.read()
            me, op = st.get("self"), st.get("opp")
            toward = 2 if (op and me and op[0] >= me[0]) else 6
            ACT.send("act1 %d" % toward)
            time.sleep(0.16)
            ACT.send("act1 8")
            time.sleep(0.10)
            hold = None if mode == "nohold" else ((toward + 4) % 8)
        settle()
        tr, warm = measure(hold)
        e = events(tr, warm)
        e.update(overlap=overlap, mode=mode, dist0=round(d0 or -1, 2))
        out.append(e)
        print("  重合=%-5s 摇杆=%-6s 起点=%.2f 伤害=%.4f 次数=%2d dist %s~%s 峰值hopp=%s"
              % (overlap, mode, e["dist0"], e["dmg"], e["n"], e["d_min"], e["d_max"], e["h_max"]))
        time.sleep(0.5)
    return out


res = {}
try:
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    for overlap in (True, False):
        for mode in ("nohold", "away"):
            key = "%s/%s" % ("overlap" if overlap else "dist1.2", mode)
            res[key] = one(overlap, mode, 3)
            xs = res[key]
            if xs:
                print("  => %-18s 平均伤害 %.4f  平均次数 %.1f"
                      % (key, sum(x["dmg"] for x in xs) / len(xs),
                         sum(x["n"] for x in xs) / len(xs)))
    io.open("../models/attack_overlap.json", "w", encoding="utf-8").write(
        json.dumps(res, ensure_ascii=False, indent=1))
    print("saved ../models/attack_overlap.json")
finally:
    try:
        ACT.close()
    except Exception:
        pass
