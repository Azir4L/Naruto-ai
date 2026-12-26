# -*- coding: utf-8 -*-
"""冲刺跨 y 轴 v10：★ 先放技能保命中，起手 0.3 s 内推杆缓存，1.0 s 后跨轴。

## 所有前面的版本都在争「推杆 vs 放技能」的先后，实测把窗口夹死在这一段：

| 推杆时刻（相对放技能） | 结果 | 证据 |
|---|---|---|
| 放技能**之前** 0.25 s | 角色先侧移 / 转身 → 技能朝空气放 → **dmg 0.0** | `steer_abs.py`：v 走 1.13 的那次 dmg=0.0；v 没走的那三次 dmg=0.12 |
| 放技能**之后** 0~0.3 s | 输入被缓存，伤害正常 0.12，**t≈1.0 s 才真的跨轴**（v 2.3~2.8） | `dash_steer_trace.py`：steer_at=0.25 时 v 峰 2.27/2.65 且 dmg 0.13 |
| 放技能**之后** ≥0.6 s | **完全丢弃**，Δv / Δu 全 0.000 | `_pr6.py`（`models/steer_delay.json`）：delay 0.6/0.9/1.2 共 9 次全 0 |

→ 正确姿势：**朝敌人起手（保伤害）→ 0.1 s 内开始推杆并一直按住 → t≈1.0 s 跨轴**。
  伤害在起手后 ~0.5 s 就结算完了，之后的跨轴不再影响命中。

## 另一条已定案的硬规矩（`_pr3.py`，各 12 次）

```
连续 move（从不 act1 8）    12/12 生效
松-按交替（每拍夹 act1 8）   6/12 生效   一半位移 0.000
```
所以推杆必须**一次按住到底**，中途任何 `act1 8` 都会打掉一半概率。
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


def one(ex, act, nm, d, start=0.08, hold_s=1.9, dur=3.2, tgt=1.6):
    """d=None → 不转向对照。否则起手后 start 秒开始推杆，一直按住 hold_s 秒。"""
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    DS.recenter(ex)
    dist0 = DS.walk_to(ex, tgt)
    if dist0 is None:
        return None, "walk_fail"
    st = ex.read()
    if st is None:
        return None, "read_fail"
    fwd = ex.dir_toward(st["self"], st["opp"])
    if fwd == 8:
        fwd = 2

    # 朝敌人 → 抬杆留空档 → 按死朝向（这一下必须成功，否则技能会打歪）
    act.send("move %d" % fwd)
    time.sleep(0.20)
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
    H.press(act, AP.NAME_IDX[nm])          # ★ 朝敌人起手（朝向已按死，命中优先）
    if d is not None:
        # ★ 起手 start 秒后开始推杆；全程不松，直到 hold_s 结束
        t_s = time.time()
        while time.time() - t_s < start:
            time.sleep(0.005)
        hold(act, d, hold_s)               # 不松杆（do_move 只 finger_move）
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "d": d, "start": start, "fwd": fwd, "d0": round(dist0, 2),
            "trace": trace, "dmg": dmg}, ""


def travel(r, t_from, t_to):
    seg = [x for x in r["trace"] if t_from <= x[0] <= t_to]
    if len(seg) < 3:
        return None
    return (round(seg[-1][2] - seg[0][2], 3), round(seg[-1][1] - seg[0][1], 3), len(seg))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--dirs", default="none,0,4")
    ap.add_argument("--start", type=float, default=0.08)
    ap.add_argument("--hold", type=float, default=1.9)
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
                    r, why = one(ex, act, nm, d, a.start, a.hold)
                    if not r:
                        bad.append((nm, ds, why))
                        print("  %-6s d=%-5s FAIL %s" % (nm, ds, why))
                        continue
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    tr = travel(r, 0.6, a.hold + 0.3) or (None, None, 0)
                    print("  %-6s d=%-5s(%s) dmg=%-7s 0.6s后 Δv=%-6s Δu=%-6s |v|峰 %.2f"
                          % (nm, ds, DIR_NAME.get(d, "—"), r["dmg"], tr[0], tr[1],
                             max(abs(s["v_min"]), abs(s["v_max"]))))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|Δv|>=0.60 跨轴；dmg>=0.09 命中）===")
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
    out = os.path.join(HERE, "..", "models", "steer_mid.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
