# -*- coding: utf-8 -*-
"""冲刺转向 v7：★ 全程不松摇杆（_pr3 实测：松-按交替只有 6/12 生效）。

## 决定性数据（`_pr3.py`，各 12 次）

```
连续 move（从不 act1 8）   12/12 生效   位移 1.08~1.26
松-按交替（每拍夹 act1 8）  6/12 生效   一半位移 0.000
```

机制（`naruto-ai/device/nrtact.c:219-248` `do_move()`）：
`act1 8` → `finger_up(0)`；下一次 `move d` → 重新 `finger_down(0)` 按中心 →
`usleep(20ms)` → `finger_move()` 到方向点。游戏侧会丢掉一部分"重新 finger_down"的首次按下
（滑动判定需要起始接触稳定），于是那一拍的推杆完全无效。

## 因此本版规则

1. **从 `face()` 开始，直到技能放完并越过冲刺窗口，绝不发 `act1 8`**。
2. 转向用 `move <d>`（只 `finger_move`，不重按），每 30 ms 重发保持按住。
3. 摇杆生效检测：**不用"发一次看有没有动"**（那个检测本身就要松杆），
   改成「持续推 pre 秒后，累计位移 > MOVE_EPS」。
4. 收尾才 `act1 8`。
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


def hold_move(act, d, secs, spam_ms=30):
    """持续按住一个方向 secs 秒（只发 move，不松杆）。"""
    t0 = time.time()
    while time.time() - t0 < secs:
        act.send("move %d" % d)
        time.sleep(spam_ms / 1000.0)


def one(ex, act, nm, steer, pre=0.30, post=1.9, dur=3.0, tgt=1.6, spam_ms=30):
    AP.prepare(act, reset=True, summon=True)
    time.sleep(0.8)
    DS.recenter(ex)
    d = DS.walk_to(ex, tgt)          # walk_to 内部会 act1 8 收尾
    if d is None:
        return None, "walk_fail"
    st = ex.read()
    if st is None:
        return None, "read_fail"
    fwd = ex.dir_toward(st["self"], st["opp"])
    if fwd == 8:
        fwd = 2

    # ---- 从这一刻起不再 act1 8 ----
    act.send("move %d" % fwd)        # 先朝敌人（技能命中需要朝向）
    time.sleep(0.18)

    if steer is not None:
        hold_move(act, steer, pre, spam_ms)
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
    H.press(act, AP.NAME_IDX[nm])    # 摇杆按着，技能只动 slot1
    if steer is not None:
        hold_move(act, steer, post, spam_ms)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "steer": steer, "pre": pre, "post": post, "fwd": fwd,
            "d0": round(d, 2), "trace": trace, "dmg": dmg}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3,c3a,c3c2,c3La")
    ap.add_argument("--steers", default="none,0,4")
    ap.add_argument("--pre", type=float, default=0.30)
    ap.add_argument("--post", type=float, default=1.9)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(6000)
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
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    vamp = max(abs(s["v_min"]), abs(s["v_max"])) if s else 0
                    print("  %-6s steer=%-5s dmg=%-7s v %+.2f..%+.2f |v|峰 %.2f  u %+.2f..%+.2f n=%d"
                          % (nm, sv, r["dmg"], s["v_min"], s["v_max"], vamp,
                             s["u_min"], s["u_max"], s["n"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|v| 峰 >= 1.0 判转向生效）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["steer"]))].append(r)
    for nm in a.acts.split(","):
        base = g.get((nm, "None")) or []
        if base:
            b = [max(abs(x["v_min"]), abs(x["v_max"])) for x in base]
            print("  %-6s baseline |v|峰 %s 均伤 %.3f"
                  % (nm, [round(v, 2) for v in b],
                     sum(x["dmg"] or 0 for x in base) / len(base)))
        for sv in a.steers.split(","):
            if sv == "none":
                continue
            xs = g.get((nm, sv)) or []
            if not xs:
                continue
            amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
            ok = sum(1 for v in amps if v >= 1.0)
            dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
            print("    steer=%-5s 生效 %d/%d  |v|峰 %s  均伤 %.3f"
                  % (sv, ok, len(xs), [round(v, 2) for v in amps], dmg))
    out = os.path.join(HERE, "..", "models", "steer_nostop.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
