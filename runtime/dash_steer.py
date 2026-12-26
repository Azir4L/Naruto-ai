# -*- coding: utf-8 -*-
"""侠佐技能冲刺途中**跨 y 轴转向**（用户 m41912 补充）。

## 用户原话

「侠佐释放三技能及其各种变式时，可以移动摇杆实现跨y轴移动攻击」

## 为什么必须重测

`runtime/move_lock.py` 测的是「技能后**立刻**连续 4 拍同方向 `act1`」，
结论 `skill3 / ult_a 位移 0.000`。但那 4 拍（0.4 s）恰好落在起手硬直里，
**根本还没进入冲刺**。所以那个结论只证明「起手阶段摇杆无效」，
不能证明「冲刺全程不能转向」。

## 度量

对每招、每个转向延迟 `delay`（拍）：
1. 面向 E（+x）起手，不转向 → 记 `baseline` 终点（Δu, Δv）。
2. 面向 E 起手，第 `delay` 拍开始把摇杆推到 **N（+v）或 S（−v）**，保持 3 拍，
   然后松杆 → 记 `steer` 终点。
3. 比较 `Δv`：如果 `steer` 的 |Δv| 明显大于 baseline，就说明**转向生效**。

`v = (y+z)/√2` 是水平纵深轴；`u = x` 是横向。跨 y 轴 = 在 `v` 上有位移。

## 为什么只用 act1 而不看画面

摇杆下发是 `do_move()` 的 `finger_down`/`finger_move`，不 finger_up；
转向只要在这条已经按下的触点上改坐标即可，不需要新协议。
"""
import argparse
import collections
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autoplay as AP
import nrt_hold as H
import pos_live as PL
import nrtnet

SQ2 = math.sqrt(2.0)


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def duv(a, b):
    ua, va = uv(a)
    ub, vb = uv(b)
    return (round(ub - ua, 3), round(vb - va, 3))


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
            return d
        ex.act.send("act1 %d" % mv)
        time.sleep(0.10)
    ex.act.send("act1 8")
    time.sleep(0.12)
    return None


def face_dir(ex, d):
    """把身体摆到方向 d 并松杆。"""
    if d == 8:
        return
    ex.act.send("act1 %d" % d)
    time.sleep(0.16)
    ex.act.send("act1 8")
    time.sleep(0.10)


def one(ex, act, nm, delay, steer, tgt=1.2):
    """delay=None 表示不转向（baseline）。"""
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    if walk_to(ex, tgt) is None:
        return None
    st = ex.read()
    if st is None:
        return None
    fwd = ex.dir_toward(st["self"], st["opp"])       # 面向敌人（冲刺方向）
    face_dir(ex, fwd)
    st = ex.read()
    if st is None:
        return None
    p0 = st["self"]
    H.press(act, AP.NAME_IDX[nm])
    if delay is not None:
        for _ in range(int(delay)):
            time.sleep(0.10)
        for _ in range(3):
            act.send("act1 %d" % steer)
            time.sleep(0.10)
        act.send("act1 8")
    # 等冲刺/动画走完
    time.sleep(1.4)
    p1 = (PL.read() or {}).get("self")
    act.send("act1 8")
    time.sleep(0.15)
    if not p1:
        return None
    du, dv = duv(p0, p1)
    return {"act": nm, "delay": delay, "steer": steer if delay is not None else None,
            "fwd": fwd, "du": du, "dv": dv,
            "len": round(math.hypot(du, dv), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--delays", default="0,2,4,6,8,10")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()
    AP.yield_panel(3000)
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    rows = []
    try:
        import panel as P
        P.set_switch(P.SW_INF_FIRE, True)      # 测与 CD 无关的量
        P.set_switch(P.SW_NO_REGEN, True)
        P.set_switch(P.SW_ENEMY_ATK, False)
        for nm in a.acts.split(","):
            if nm not in AP.NAME_IDX:
                print("  skip unknown act", nm)
                continue
            # baseline：不转向
            for _ in range(a.reps):
                r = one(ex, act, nm, None, None)
                if r:
                    rows.append(r)
                    print("  %-6s baseline            du=%+6.3f dv=%+6.3f len=%.3f"
                          % (nm, r["du"], r["dv"], r["len"]))
            # 转向：N(+v)=0 与 S(-v)=4，两个方向各测
            for delay in [int(x) for x in a.delays.split(",") if x.strip()]:
                for steer in (0, 4):
                    for _ in range(a.reps):
                        r = one(ex, act, nm, delay, steer)
                        if r:
                            rows.append(r)
                            print("  %-6s delay=%-2d steer=%d    du=%+6.3f dv=%+6.3f len=%.3f"
                                  % (nm, delay, steer, r["du"], r["dv"], r["len"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（dv 相对 baseline 的增量越大 = 转向越有效）===")
    base = collections.defaultdict(list)
    for r in rows:
        if r["delay"] is None:
            base[r["act"]].append(r)
    for nm in a.acts.split(","):
        bs = base.get(nm) or []
        if not bs:
            continue
        b_v = sum(x["dv"] for x in bs) / len(bs)
        b_u = sum(x["du"] for x in bs) / len(bs)
        print("  %-6s baseline du=%+.3f dv=%+.3f (n=%d)" % (nm, b_u, b_v, len(bs)))
        by_delay = collections.defaultdict(list)
        for r in rows:
            if r["delay"] is not None and r["act"] == nm:
                by_delay[r["delay"]].append(r)
        for d in sorted(by_delay):
            xs = by_delay[d]
            mv = sum(abs(x["dv"] - b_v) for x in xs) / len(xs)
            print("    delay=%-2d n=%d  |Δdv| 平均 %.3f  dv 取值 %s"
                  % (d, len(xs), mv, [round(x["dv"], 2) for x in xs]))
    out = os.path.join(HERE, "..", "models", "dash_steer.json")
    json.dump({"rows": rows, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
