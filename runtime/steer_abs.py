# -*- coding: utf-8 -*-
"""冲刺跨 y 轴 v9：★ 用**绝对方位**（N=0 / S=4），而不是相对朝向的偏移。

## 为什么要这一版（前面几版的口径错了）

`steer_diag.py` 里我用 `(fwd + k) % 8`，以为 `k=2` 是"跨 y 轴"。实际上 `fwd` 是
**朝向敌人的 8 向**，它本身可能是斜的 —— `fwd + 2` 转 90° 后落在哪个世界轴上完全
取决于敌人站在哪。所以那里量到的 `|v|峰 0.00` / `|u| 2.74` 说明：
**那次转的是 u 轴，根本不是用户说的 y 轴（`v = (y+z)/√2`）。**

## 本版口径

方向一律用**绝对值**：`0 = N(+v)`、`4 = S(-v)`、`2 = E(+u)`、`6 = W(-u)`。
对照组 `d=2`（朝 +u）。全部走同一套"先按杆 → 放技能 → 继续按住"流程。

判据两条必须同时看：
- `|Δv| >= 0.60`  跨 y 轴了
- `dmg >= 0.09`   还打中了

## 摇杆可靠性（`_pr3.py` / `_pr5.py` 实测）

抬杆后立刻重按只有 6/12 生效；留 0.30 s 空档 → 12/12。
所以本版 `aim_alive()` 抬杆后固定 `sleep(SETTLE_UP=0.32)`，再用**持续推 0.22 s**
（不是推一下就量）确认生效，失败就整段重来一次。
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
SETTLE_UP = 0.32
WAKE_EPS = 0.10
DIR_NAME = {0: "N(+v)", 2: "E(+u)", 4: "S(-v)", 6: "W(-u)"}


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


def aim_alive(ex, act, d, tries=3):
    """抬杆 → 空档 → 持续推 0.22s → 量位移。失败重来。"""
    for _ in range(tries):
        act.send("act1 8")
        time.sleep(SETTLE_UP)
        a = (PL.read() or {}).get("self")
        if not a:
            continue
        hold(act, d, 0.22)
        b = (PL.read() or {}).get("self")
        if not b:
            continue
        p, q = uv(a), uv(b)
        if abs(p[0] - q[0]) + abs(p[1] - q[1]) >= WAKE_EPS:
            return True
    return False


def one(ex, act, nm, d, pre=0.20, post=2.0, dur=3.2, tgt=1.6):
    """d=None → 不推杆对照；否则先按 d 再放技能，再继续按住 post 秒。"""
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    DS.recenter(ex)
    dist0 = DS.walk_to(ex, tgt)
    if dist0 is None:
        return None, "walk_fail"

    alive = None
    if d is None:
        act.send("act1 8")
        time.sleep(SETTLE_UP)
    else:
        alive = aim_alive(ex, act, d)
        hold(act, d, pre)

    p_mid = (PL.read() or {}).get("self")
    if not p_mid:
        act.send("act1 8")
        return None, "read_fail"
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
    if d is not None:
        hold(act, d, post)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "d": d, "alive": alive, "d0": round(dist0, 2),
            "trace": trace, "dmg": dmg}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--dirs", default="none,2,0,4")
    ap.add_argument("--pre", type=float, default=0.20)
    ap.add_argument("--post", type=float, default=2.0)
    ap.add_argument("--reps", type=int, default=4)
    a = ap.parse_args()

    AP.yield_panel(9000)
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
            for ds in a.dirs.split(","):
                d = None if ds == "none" else int(ds)
                for _ in range(a.reps):
                    r, why = one(ex, act, nm, d, a.pre, a.post)
                    if not r:
                        bad.append((nm, ds, why))
                        print("  %-6s d=%-5s FAIL %s" % (nm, ds, why))
                        continue
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    print("  %-6s d=%-5s(%s) alive=%-5s dmg=%-7s v %+.2f..%+.2f |Δv| %.2f"
                          % (nm, ds, DIR_NAME.get(d, "—"), r["alive"], r["dmg"],
                             s["v_min"], s["v_max"],
                             max(abs(s["v_min"]), abs(s["v_max"]))))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|Δv|>=0.60 跨轴，dmg>=0.09 命中）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["d"]))].append(r)
    for nm in a.acts.split(","):
        print("  %-6s" % nm)
        for ds in a.dirs.split(","):
            xs = g.get((nm, ds)) or []
            if not xs:
                continue
            dv = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
            cross = sum(1 for v in dv if v >= 0.60)
            hit = sum(1 for x in xs if (x["dmg"] or 0) >= 0.09)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            print("    d=%-5s %-7s 跨轴 %d/%d  命中 %d/%d  均伤 %.3f  |Δv| %s"
                  % (ds, DIR_NAME.get(None if ds == "none" else int(ds), "—"),
                     cross, len(xs), hit, len(xs), dmg, [round(v, 2) for v in dv]))
    out = os.path.join(HERE, "..", "models", "steer_abs.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
