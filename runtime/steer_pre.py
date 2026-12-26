# -*- coding: utf-8 -*-
"""冲刺转向 v5：★ 先拉住摇杆，再放技能（用户 m41993 给出的正确机制）。

## 用户原话（m41993）

「如果你想要稍微向上跨y轴释放三技能及其变式，你就要拉住上摇杆的同时释放技能」

## 之前 v2~v4 全都做错了

| 版本 | 做法 | 结果 |
|---|---|---|
| `dash_steer_trace.py` | 放技能 → 第 steer_at 秒发**一次** `act1 <steer>` | 一半中一半不中 |
| `steer_hold.py` | 放技能 → 从 steer_at 起**持续重发** `act1 <steer>` | 3/4 不中 |
| `steer_move.py` | 放技能 → 持续重发纯 `move <steer>`（不碰 slot1） | 1/3 中 |

→ 三个版本的共同错误：**摇杆是在技能开始之后才推的**。而游戏的判定是
「技能释放那一刻摇杆朝向是什么」—— 起手时摇杆没推，冲刺方向就已经定了，
之后再推只能产生一点点残差不完整的位移（实测 `|v|峰 0.38`，对应 v4 里那些
"生效但只有 0.25~0.38"的样本；真正生效是 `2.65`）。

## 本版做法

```
1. move <steer>            ← 先推摇杆（slot0 finger_down + finger_move）
2. 每 30 ms 重发 move <steer>，保持按住 ≥ PRE_HOLD 秒
3. H.press(act, idx)       ← 摇杆还按着的时候放技能（只动 slot1，不碰 slot0）
4. 继续每 30 ms 重发 move <steer>，直到 steer_at + POST_HOLD 秒
5. act1 8                  ← 松摇杆
```

`move` 走 `nrtact.c:391` → `do_move()`，`act1 <dir>` 走 `do_index() → do_move() + do_btn_up()`
（后者会顺手抬 slot1，虽然技能键本来已抬起，但语义上不该在放技能期间碰它）。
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


def one(ex, act, nm, steer, pre=0.25, post=1.9, dur=2.9, tgt=1.6, spam_ms=30):
    """先按住 steer 方向 pre 秒 → 放技能 → 继续按住 post 秒。"""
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
    sent = [0, 0]          # [推摇杆次数, 技能后推摇杆次数]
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

    if steer is None:
        H.press(act, AP.NAME_IDX[nm])
        th.join()
    else:
        # ---- 1) 先推摇杆并保持 ----
        t_skill = None
        while time.time() - t0 < pre:
            act.send("move %d" % steer)
            sent[0] += 1
            time.sleep(spam_ms / 1000.0)
        # ---- 2) 摇杆按着的时候放技能 ----
        t_skill = time.time() - t0
        H.press(act, AP.NAME_IDX[nm])
        # ---- 3) 继续按住 ----
        end = t_skill + post
        while time.time() - t0 < end:
            act.send("move %d" % steer)
            sent[0] += 1
            sent[1] += 1
            time.sleep(spam_ms / 1000.0)
        th.join()

    act.send("act1 8")
    time.sleep(0.2)
    pr = PL.read() or {}
    p1 = pr.get("self")
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "steer": steer, "pre": pre, "post": post,
            "t_skill": None if steer is None else round(t_skill, 3),
            "fwd": fwd, "sent": sent, "d0": round(d, 2), "trace": trace,
            "dmg": dmg,
            "end": None if not p1 else (round(uv(p1)[0] - u0, 3), round(uv(p1)[1] - v0, 3))}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3")
    ap.add_argument("--steers", default="none,0,4")
    ap.add_argument("--pre", type=float, default=0.25)
    ap.add_argument("--post", type=float, default=1.9)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    AP.yield_panel(4800)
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
        b = [max(abs(x["v_min"]), abs(x["v_max"])) for x in base]
        print("  %-6s baseline n=%d |v|峰 %s 均伤 %.3f"
              % (nm, len(base), [round(v, 2) for v in b],
                 sum(x["dmg"] or 0 for x in base) / len(base) if base else 0))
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
    out = os.path.join(HERE, "..", "models", "steer_pre.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
