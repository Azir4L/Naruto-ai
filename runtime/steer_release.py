# -*- coding: utf-8 -*-
"""冲刺转向 v6：决定性实验 —— 摇杆在技能后**立刻松开**，看 v 是否继续增长。

## 为什么还要再做一版（v5 的测量被污染）

`steer_pre.py`（v5）先按住 steer 25 ms 再放技能，确实出现了 `|v|峰 2.80` 的成功样本，
但逐帧看是这样：

```
t=0.73 u=-0.87 v=+1.92   ← 预按 0.25 s 期间角色已经在往北走（走路位移）
t=1.26 u=-0.91 v=+1.92   ← 稳定
t=1.32 u=-0.91 v=+2.14   ← 这里开始涨
t=1.53 u=-0.91 v=+2.80
```

`v` 里的 1.92 是**走路**走出来的，只有最后的 +0.88 可能来自冲刺 → 分不清是走路还是冲刺。

## 本版判据

```
1. move <steer> 预按 pre 秒（并确认角色真的在动，没动就 act1 8 重按）
2. H.press(act, idx)                      ← 摇杆按着放技能
3. 只再保持 post=0.25 s，然后 act1 8      ← ★ 立刻松摇杆
4. 继续采样到 dur=3.0 s                   ← 摇杆已松，之后的 v 变化只能是冲刺
```

判据：**松开摇杆之后 `v` 继续增长 >= 0.60 身位** → 冲刺真的继承了摇杆方向。
同时记录「预按时是否真的在动」（`pre_moved`），那是成功/失败的真正分水岭。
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
MOVE_EPS = 0.12        # 预按 0.15 s 内 uv 变化超过这个才算「摇杆真的生效」


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def hp_o():
    try:
        import htable as HT
        r = HT.read_pair()
        return None if r is None else r[1]
    except Exception:
        return None


def stick_on(ex, act, steer, tries=4):
    """推摇杆并确认角色真的动了；没动就 act1 8 重按（游戏会丢弃首次 finger_down）。"""
    for _ in range(tries):
        p0 = (PL.read() or {}).get("self")
        if not p0:
            return False
        act.send("move %d" % steer)
        time.sleep(0.15)
        p1 = (PL.read() or {}).get("self")
        if not p1:
            return False
        a, b = uv(p0), uv(p1)
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) >= MOVE_EPS:
            return True
        act.send("act1 8")          # 释放，逼下一次 move 重新 finger_down
        time.sleep(0.12)
    act.send("act1 8")
    time.sleep(0.10)
    return False


def one(ex, act, nm, steer, pre=0.35, post=0.25, dur=3.0, tgt=1.6, spam_ms=30):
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

    pre_moved = False
    if steer is not None:
        pre_moved = stick_on(ex, act, steer)
        t_pre = time.time()
        while time.time() - t_pre < pre:
            act.send("move %d" % steer)
            time.sleep(spam_ms / 1000.0)

    st = ex.read()
    if st is None:
        act.send("act1 8")
        return None, "read_fail2"
    u0, v0 = uv(st["self"])
    h0 = hp_o()
    hp_min = h0
    trace = []
    t_rel = [None]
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
        end = post
        while time.time() - t0 < end:
            act.send("move %d" % steer)
            time.sleep(spam_ms / 1000.0)
        act.send("act1 8")                 # ★ 立刻松摇杆
        t_rel[0] = round(time.time() - t0, 3)
    th.join()
    act.send("act1 8")
    time.sleep(0.15)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "steer": steer, "pre": pre, "post": post,
            "pre_moved": pre_moved, "t_rel": t_rel[0],
            "fwd": fwd, "d0": round(d, 2), "trace": trace, "dmg": dmg}, ""


def post_release_travel(r):
    """松摇杆之后 v/u 各自还走了多远（这才是冲刺真正跨的轴）。"""
    tr = r["trace"]
    if not tr or r["t_rel"] is None:
        return None
    after = [x for x in tr if x[0] >= r["t_rel"]]
    if len(after) < 3:
        return None
    v0 = after[0][2]
    u0 = after[0][1]
    vs = [x[2] for x in after]
    us = [x[1] for x in after]
    return {"v_after": round(max(vs, key=abs) - v0, 3),
            "u_after": round(max(us, key=abs) - u0, 3),
            "n": len(after)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3")
    ap.add_argument("--steers", default="none,0,4")
    ap.add_argument("--pre", type=float, default=0.35)
    ap.add_argument("--post", type=float, default=0.25)
    ap.add_argument("--reps", type=int, default=4)
    a = ap.parse_args()

    AP.yield_panel(5400)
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
                    r, why = one(ex, act, nm, steer, a.pre, a.post)
                    if not r:
                        bad.append((nm, sv, why))
                        print("  %-6s steer=%-5s FAIL %s" % (nm, sv, why))
                        continue
                    r["pr"] = post_release_travel(r)
                    rows.append(r)
                    pr = r["pr"] or {}
                    print("  %-6s steer=%-5s premv=%-5s dmg=%-7s 松杆后 v %+.2f u %+.2f (n=%s)"
                          % (nm, sv, r["pre_moved"], r["dmg"],
                             pr.get("v_after", 0), pr.get("u_after", 0), pr.get("n")))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（松杆后 |Δv| >= 0.60 判冲刺跨轴）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["steer"]))].append(r)
    for nm in a.acts.split(","):
        for sv in a.steers.split(","):
            xs = g.get((nm, sv)) or []
            if not xs:
                continue
            dv = [abs((x["pr"] or {}).get("v_after", 0)) for x in xs]
            ok = sum(1 for v in dv if v >= 0.60)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            pm = sum(1 for x in xs if x["pre_moved"])
            print("  %-6s steer=%-5s  跨轴 %d/%d  |Δv| %s  预按生效 %d/%d  均伤 %.3f"
                  % (nm, sv, ok, len(xs), [round(v, 2) for v in dv], pm, len(xs), dmg))
    out = os.path.join(HERE, "..", "models", "steer_release.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
