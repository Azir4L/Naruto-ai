# -*- coding: utf-8 -*-
"""冲刺转向 v8：符合真实机制的实现 —— 先按住摇杆、再放技能，且方向用**斜向**保住朝向。

## 从 _pr3 / _pr5 学到的手感（设备侧真实语义）

```
act1 8 之后 0.02 s 就重新 move   → 6/12 生效（一半被游戏丢弃）
act1 8 之后 0.30 s 才重新 move   → 12/12 生效
```

`do_move()` 在 `g_slot_active[0]==0` 时会 `finger_down(0)` 按中心 + `usleep(20ms)` +
`finger_move()`。游戏侧对"抬起后立刻重按"的触点会丢弃一次，所以要留 ~0.3 s 间隔。

## 从 _pr6 学到的机制（决定性的）

```
放技能后 0.0s 开始推 → 1/3 生效（Δv 1.01 / 0 / 0）
放技能后 0.6s / 0.9s / 1.2s 开始推 → 0/9 生效，Δv 与 Δu 全 0.000
```

→ **技能期间新按下的摇杆完全被丢弃**（不是"只锁位移"，是连触点都不认）。
所以必须"摇杆先按着，技能后放"——这就是用户 m41993 说的顺序。
一旦按着，冲刺/后摇结束（t≈1.0 s）时位移才开始，v 轴最多走 2.6~2.8 身位。

## 本版的关键改动：方向要用**斜向**

纯垂直方向（fwd±2）会把角色转开、技能打空（`steer_pre` 里 Δv 2.8 那次 `dmg=0.0`）。
所以本版按 `fwd + k` 取方向：`k=0` 正对、`k=±1` 斜向 45°、`k=±2` 垂直。
同时输出 Δv（跨轴距离）与伤害，两者一起看才知道「跨轴攻击」是否成立。
"""
import argparse
import collections
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import dash_steer_trace as DS
import nrtnet
import autoplay as AP
import pos_live as PL
import nrt_hold as H

SQ2 = 1.4142135623730951
SETTLE_UP = 0.30       # 抬杆后到重新按下之间必须留的空档（_pr3 实测 0.02s 只有 6/12）
WAKE_EPS = 0.10


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def hp_o():
    try:
        import htable as HT
        r = HT.read_pair()
        return None if r is None else r[1]
    except Exception:
        return None


def hold(act, d, secs, spam=0.03):
    t0 = time.time()
    while time.time() - t0 < secs:
        act.send("move %d" % d)
        time.sleep(spam)


def aim_alive(ex, act, d):
    """抬杆 → 等 SETTLE_UP → 按住 d 0.20 s → 量位移，确认摇杆真的在工作。"""
    act.send("act1 8")
    time.sleep(SETTLE_UP)
    a = (PL.read() or {}).get("self")
    if not a:
        return False
    hold(act, d, 0.20)
    b = (PL.read() or {}).get("self")
    if not b:
        return False
    p, q = uv(a), uv(b)
    return abs(p[0] - q[0]) + abs(p[1] - q[1]) >= WAKE_EPS


def one(ex, act, nm, k, pre=0.25, post=1.9, dur=3.2, tgt=1.6):
    """k=None → 不转向对照；否则方向 = (fwd + k) % 8。"""
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    DS.recenter(ex)
    d = DS.walk_to(ex, tgt)
    if d is None:
        return None, "walk_fail"
    st = ex.read()
    if st is None:
        return None, "read_fail"
    fwd = ex.dir_toward(st["self"], st["opp"])
    if fwd == 8:
        fwd = 2

    steer = None if k is None else (fwd + int(k)) % 8
    alive = None
    if steer is not None:
        alive = aim_alive(ex, act, steer)
        hold(act, steer, pre)          # 继续按住（不抬杆、不切换）
    else:
        act.send("act1 8")
        time.sleep(SETTLE_UP)

    p_mid = (PL.read() or {}).get("self")
    if not p_mid:
        act.send("act1 8")
        return None, "read_fail2"
    u0, v0 = uv(p_mid)
    h0 = hp_o()
    hp_min = h0
    trace = []
    t0 = time.time()

    def sampler():
        nonlocal hp_min
        while time.time() - t0 < dur:
            pr = PL.read()
            p = (pr or {}).get("self")
            if p:
                u, v = uv(p)
                trace.append((round(time.time() - t0, 3), round(u - u0, 3), round(v - v0, 3)))
            hh = hp_o()
            if hh is not None:
                hp_min = hh if hp_min is None else min(hp_min, hh)
            time.sleep(0.04)

    th = threading.Thread(target=sampler)
    th.start()
    H.press(act, AP.NAME_IDX[nm])
    if steer is not None:
        hold(act, steer, post)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "k": k, "steer": steer, "fwd": fwd, "alive": alive,
            "d0": round(d, 2), "trace": trace, "dmg": dmg}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--ks", default="none,0,1,2")
    ap.add_argument("--pre", type=float, default=0.25)
    ap.add_argument("--post", type=float, default=1.9)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(7200)
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    rows, bad = [], []
    try:
        import panel as P
        P.set_switch(P.SW_INF_FIRE, True)
        P.set_switch(P.SW_NO_REGEN, True)
        P.set_switch(P.SW_ENEMY_ATK, False)
        for nm in a.acts.split(","):
            if nm not in AP.NAME_IDX:
                print("  skip", nm)
                continue
            for ks in a.ks.split(","):
                k = None if ks == "none" else int(ks)
                for _ in range(a.reps):
                    r, why = one(ex, act, nm, k, a.pre, a.post)
                    if not r:
                        bad.append((nm, ks, why))
                        print("  %-6s k=%-5s FAIL %s" % (nm, ks, why))
                        continue
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    vamp = max(abs(s["v_min"]), abs(s["v_max"])) if s else 0
                    print("  %-6s k=%-5s alive=%-5s dmg=%-7s v %+.2f..%+.2f |v|峰 %.2f u %+.2f..%+.2f"
                          % (nm, ks, r["alive"], r["dmg"], s["v_min"], s["v_max"],
                             vamp, s["u_min"], s["u_max"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|v| 峰 >= 1.0 判跨轴；伤害 >= 0.09 判命中）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["k"]))].append(r)
    for nm in a.acts.split(","):
        print("  %-6s" % nm)
        for ks in a.ks.split(","):
            xs = g.get((nm, ks)) or []
            if not xs:
                continue
            amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
            cross = sum(1 for v in amps if v >= 1.0)
            hit = sum(1 for x in xs if (x["dmg"] or 0) >= 0.09)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            print("    k=%-5s 跨轴 %d/%d  命中 %d/%d  均伤 %.3f  |v|峰 %s"
                  % (ks, cross, len(xs), hit, len(xs), dmg, [round(v, 2) for v in amps]))
    out = os.path.join(HERE, "..", "models", "steer_diag.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
