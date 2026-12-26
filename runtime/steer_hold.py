# -*- coding: utf-8 -*-
"""冲刺转向 v3：整个冲刺窗口**持续按住**摇杆，而不是只在某时刻发一次。

## 为什么重写（v1/v2 的失败）

`dash_steer_trace.py` 的 `one()` 只在 `steer_at` 那一刻发**一次** `act1 <steer>`，
然后什么都不做。逐帧轨迹（`models/dash_steer_trace.json` 里 skill3 的成功样本）：

```
t=0.22 u=-0.717 v=+0.000     ← 起手硬直，摇杆无效
t=0.96 u=-0.917 v=+0.000
t=1.01 u=-0.917 v=+0.117     ← ★ 真正的位移窗口从这里开始
t=1.06 u=-0.917 v=+0.332
...  每 50 ms 涨 +0.19~0.21（≈4 单位/秒）
t=1.64 u=-0.917 v=+2.272     ← 窗口结束
t=1.95 u=-0.917 v=+2.272     回落到静止
```

→ **跨 y 轴的窗口在 t≈1.0~1.65 s**，而 v2 在 0.25 s 就把摇杆"发"完了。
成功/失败各占一半，纯看那一次 `act1` 的触点在窗口到来时还在不在。

## 本版做法

`steer_at` 只决定"从第几秒开始按"，之后**每 50 ms 重发一次同方向** `act1 <steer>`，
一直到 `steer_at + hold` 秒。这对应 AGENTS 记录的真机语义：
`do_move()` 只 `finger_down` 一次、之后全是 `finger_move`，所以"每拍重发同方向"
= 一直按住 = 摇杆保持在该方向。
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


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def hp_o():
    try:
        import htable as HT
        r = HT.read_pair()
        return None if r is None else r[1]
    except Exception:
        return None


def one(ex, act, nm, steer, steer_at, hold=1.8, dur=2.6, tgt=1.6, spam_ms=50):
    """放技能 + 从 steer_at 起持续按住 steer 方向 hold 秒，全程 20Hz 采轨迹。"""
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
    DS.face(ex, fwd)
    st = ex.read()
    if st is None:
        return None, "read_fail2"
    u0, v0 = uv(st["self"])
    h0 = hp_o()
    hp_min = h0
    trace = []
    sent = [0]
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
            time.sleep(0.05)

    th = threading.Thread(target=sampler)
    th.start()
    H.press(act, AP.NAME_IDX[nm])
    if steer is not None:
        # 等到 steer_at
        while time.time() - t0 < steer_at:
            time.sleep(0.005)
        # ★ 持续按住：每 spam_ms 重发一次，直到 steer_at + hold
        end = steer_at + hold
        while time.time() - t0 < end:
            act.send("act1 %d" % steer)
            sent[0] += 1
            time.sleep(spam_ms / 1000.0)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    pr = PL.read() or {}
    p1 = pr.get("self")
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "steer": steer, "steer_at": steer_at, "hold": hold,
            "fwd": fwd, "sent": sent[0], "d0": round(d, 2), "trace": trace,
            "dmg": dmg,
            "end": None if not p1 else (round(uv(p1)[0] - u0, 3), round(uv(p1)[1] - v0, 3))}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--steers", default="none,0,4")
    ap.add_argument("--times", default="0.0,0.3,0.8")
    ap.add_argument("--hold", type=float, default=1.8)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(3600)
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
                times = [0.0] if steer is None else [float(x) for x in a.times.split(",")]
                for ts in times:
                    for _ in range(a.reps):
                        r, why = one(ex, act, nm, steer, ts, a.hold)
                        if not r:
                            bad.append((nm, sv, ts, why))
                            print("  %-6s steer=%-5s t=%.2f FAIL %s" % (nm, sv, ts, why))
                            continue
                        s = DS.analyse(r)
                        r.update(s)
                        rows.append(r)
                        vamp = max(abs(s["v_min"]), abs(s["v_max"])) if s else 0
                        print("  %-6s steer=%-5s t=%.2f dmg=%-7s v %+.2f..%+.2f |v|峰 %.2f  n=%d"
                              % (nm, sv, ts, r["dmg"], s["v_min"], s["v_max"], vamp, s["n"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|v| 峰 >= 1.0 判转向生效）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["steer"]), r["steer_at"])].append(r)
    for nm in a.acts.split(","):
        print("  %-6s" % nm)
        for sv in a.steers.split(","):
            for key in sorted(g):
                if key[0] != nm or key[1] != sv:
                    continue
                xs = g[key]
                amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
                ok = sum(1 for v in amps if v >= 1.0)
                dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
                print("    steer=%-5s t=%.2f  生效 %d/%d  |v|峰 %s  均伤 %.3f"
                      % (sv, key[2], ok, len(xs), [round(v, 2) for v in amps], dmg))
    out = os.path.join(HERE, "..", "models", "steer_hold.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
