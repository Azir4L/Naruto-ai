# -*- coding: utf-8 -*-
"""冲刺转向 v4：用纯 `move <dir>` 协议命令（不碰技能键 slot1）。

## 为什么 v3 还是有一半失败

`act1 <dir>` 走 `naruto-ai/device/nrtact.c:332` 的 `do_index()`：

```c
if (best < NRT_NUM_MOVE) {        /* 0..7 摇杆方向 */
    do_move(best);
    do_btn_up();                  /* ★ 顺手把 slot1（技能键）抬起来 */
}
```

而技能键在 `do_index(9..16)` 里是 `do_btn_down(b) → usleep(g_hold_ms) → do_btn_up()`，
**按住时长只有 `g_hold_ms`（默认 ~60 ms）**。所以「技能 + 摇杆」这个组合的真实顺序是：

1. 按下技能键，60 ms 后抬起 → 引擎记住"要放技能"
2. 之后每一拍 `act1 <dir>` 都 `do_move()` + `do_btn_up()`（此时 slot1 本来就已抬起，无害）

那为什么一半失败？因为 `do_move()` 里 `g_slot_active[0]` 的语义是**摇杆触点是否还按着**。
`act1 8`（still）会 `finger_up(0)`，之后第一次 `do_move(dir)` 才重新 `finger_down(0)` +
`usleep(20ms)` + `finger_move(0)` —— 这 20 ms 的"先按中心"延迟正好可能错过冲刺窗口。

## 本版做法

用协议里的 `move <dir>`（`nrtact.c:391`），它**只调 `do_move()`，不动 slot1**；
摇杆一旦 `g_slot_active[0]=1` 就一直是 `finger_move()`（不重新 finger_down，没有 20 ms 延迟），
每 50 ms 重发一次即可保持按住。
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


def one(ex, act, nm, steer, steer_at, hold=1.9, dur=2.8, tgt=1.6, spam_ms=50):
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
        while time.time() - t0 < steer_at:
            time.sleep(0.005)
        end = steer_at + hold
        while time.time() - t0 < end:
            act.send("move %d" % steer)     # ★ 纯移动，不碰 slot1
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
    ap.add_argument("--times", default="0.0,0.4")
    ap.add_argument("--hold", type=float, default=1.9)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(4200)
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
                        print("  %-6s steer=%-5s t=%.2f dmg=%-7s v %+.2f..%+.2f |v|峰 %.2f n=%d"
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
        base = [r for r in rows if r["act"] == nm and r["steer"] is None]
        b_amp = max([max(abs(x["v_min"]), abs(x["v_max"])) for x in base] or [0])
        print("  %-6s  baseline |v|峰 %.2f" % (nm, b_amp))
        for key in sorted(g, key=lambda k: (k[0], str(k[1]), k[2])):
            if key[0] != nm or key[1] == "None":
                continue
            xs = g[key]
            amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
            ok = sum(1 for v in amps if v >= 1.0)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            print("    steer=%-5s t=%.2f  生效 %d/%d  |v|峰 %s  均伤 %.3f"
                  % (key[1], key[2], ok, len(xs), [round(v, 2) for v in amps], dmg))
    out = os.path.join(HERE, "..", "models", "steer_move.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
