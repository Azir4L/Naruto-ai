# -*- coding: utf-8 -*-
"""侠佐三技能（及其变式）冲刺轨迹 + 摇杆转向，20Hz 采样。

## 为什么要这个脚本

`dash_steer.py` 首跑所有格子的 `du/dv` 都是 `0.000`，连 baseline 都是 0
—— 这不可能（skill3 的 DASH 表是 3.24，hold_probe 也测到它 10/10 命中、
均伤 0.1196）。说明端点比较法在这里失效了：要么技能根本没放出来，
要么位移在 1.4 s 内已经回到原处。

所以改成**逐帧轨迹**：起手后 20 Hz 连续采 `(t, u, v)`，同一轮里记血量，
用「伤害有没有掉」确认技能真的放出来了。

## 用户 m41912 原话

「侠佐释放三技能及其各种变式时，可以移动摇杆实现跨y轴移动攻击」

三技能的变式在本项目动作空间里是 `c3c2`（三划二）/`c3a`（双剑齐鸣）/
`c3La`（长按派生），加上 `skill3` 本体，四个都测。

## 采样设计

- `t=0` 按下技能；之后每 50 ms 采一次，采 2.0 s（40 帧）。
- 转向模式：`none`（不碰摇杆）/ `N`（+v，dir 0）/ `S`（−v，dir 4）/
  `NE`(1) / `NW`(7)，从 `steer_at` 秒开始推到结束。
- 输出完整轨迹，`analyse` 打印 `u`/`v` 的极值、终点，以及相对起点的最大偏移。
"""
import argparse
import collections
import json
import math
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autoplay as AP
import htable as HT
import nrt_hold as H
import nrtnet
import pos_live as PL

SQ2 = math.sqrt(2.0)


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def hp_o():
    try:
        return HT.read_pair()[1]
    except Exception:
        return None


def recenter(ex, max_ticks=80, tol=1.4):
    """先回中场：贴墙时 dir_away 会被墙挡住，dist 永远调不到目标。

    ★ 实测（_dbg.py）：self 恒 (-7.75,-2.70,-2.70) 卡在 -x 墙，opp 在 0.09~0.52
      之间，`walk_to(1.6)` 全部 FAIL —— 因为 dir_away 朝 -x 推，撞墙不动。
    """
    for _ in range(max_ticks):
        st = ex.read()
        if st is None or not st.get("self"):
            return False
        me = st["self"]
        if abs(me[0]) <= tol:
            ex.act.send("act1 8")
            time.sleep(0.12)
            return True
        d = ex.dir_center(me)
        ex.act.send("act1 %d" % d)
        time.sleep(0.10)
    ex.act.send("act1 8")
    time.sleep(0.12)
    return False


def walk_to(ex, tgt, tol=0.25, max_ticks=110):
    for _ in range(max_ticks):
        st = ex.read()
        if st is None or st.get("dist") is None:
            return None
        d = st["dist"]
        if abs(d - tgt) <= tol:
            ex.act.send("act1 8")
            time.sleep(0.12)
            return d
        mv = ex.dir_toward(st["self"], st["opp"]) if d > tgt else ex.dir_away(st["self"], st["opp"])
        if mv == 8:
            mv = ex.dir_away(st["self"], st["opp"])
        if mv == 8:
            return None
        ex.act.send("act1 %d" % mv)
        time.sleep(0.10)
    ex.act.send("act1 8")
    time.sleep(0.12)
    return None


def face(ex, d):
    ex.act.send("act1 %d" % d)
    time.sleep(0.16)
    ex.act.send("act1 8")
    time.sleep(0.10)


def one(ex, act, nm, steer, steer_at, dur=2.0, tgt=1.6):
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    recenter(ex)
    d = walk_to(ex, tgt)
    if d is None:
        return None, "walk_fail"
    st = ex.read()
    if st is None:
        return None, "read_fail"
    fwd = ex.dir_toward(st["self"], st["opp"])
    if fwd == 8:
        fwd = 2
    face(ex, fwd)
    st = ex.read()
    if st is None:
        return None, "read_fail2"
    p0 = st["self"]
    u0, v0 = uv(p0)
    h0 = hp_o()
    hp_min = h0

    trace = []
    t0 = time.time()
    H.press(act, AP.NAME_IDX[nm])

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
            time.sleep(0.05)

    th = threading.Thread(target=sampler)
    th.start()
    if steer is not None:
        while time.time() - t0 < steer_at:
            time.sleep(0.01)
        act.send("act1 %d" % steer)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    pr = PL.read() or {}
    p1 = pr.get("self")
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "steer": steer, "steer_at": steer_at, "fwd": fwd,
            "d0": round(d, 2), "trace": trace, "dmg": dmg,
            "end": None if not p1 else (round(uv(p1)[0] - u0, 3), round(uv(p1)[1] - v0, 3))}, ""


def analyse(r):
    tr = r["trace"]
    if not tr:
        return {}
    us = [x[1] for x in tr]
    vs = [x[2] for x in tr]
    return {"u_min": min(us), "u_max": max(us), "v_min": min(vs), "v_max": max(vs),
            "u_end": us[-1], "v_end": vs[-1], "n": len(tr)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--steers", default="none,0,4")
    ap.add_argument("--steer-at", type=float, default=0.25)
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()
    AP.yield_panel(3000)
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
            for sv in a.steers.split(","):
                steer = None if sv == "none" else int(sv)
                for _ in range(a.reps):
                    r, why = one(ex, act, nm, steer, a.steer_at)
                    if not r:
                        bad.append((nm, sv, why))
                        print("  %-6s steer=%-5s FAIL %s" % (nm, sv, why))
                        continue
                    s = analyse(r)
                    r.update(s)
                    rows.append(r)
                    print("  %-6s steer=%-5s dmg=%-7s u %+.2f..%+.2f  v %+.2f..%+.2f  终点(%+.2f,%+.2f) n=%d"
                          % (nm, sv, r["dmg"], s["u_min"], s["u_max"], s["v_min"], s["v_max"],
                             s["u_end"], s["v_end"], s["n"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总 ===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["steer"]))].append(r)
    for nm in a.acts.split(","):
        base = g.get((nm, "none")) or []
        b_v = sum(abs(x["v_max"] - x["v_min"]) for x in base) / len(base) if base else None
        print("  %-6s" % nm)
        for sv in a.steers.split(","):
            xs = g.get((nm, sv)) or []
            if not xs:
                continue
            vm = sum(abs(x["v_max"] - x["v_min"]) for x in xs) / len(xs)
            um = sum(abs(x["u_max"] - x["u_min"]) for x in xs) / len(xs)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            tag = ""
            if b_v is not None and sv != "none":
                tag = "  (v 幅度 %.2f vs 不转向 %.2f)" % (vm, b_v)
            print("    steer=%-5s n=%d  u 幅度 %.2f  v 幅度 %.2f  均伤 %.3f%s"
                  % (sv, len(xs), um, vm, dmg, tag))
    out = os.path.join(HERE, "..", "models", "dash_steer_trace.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
