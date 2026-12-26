# -*- coding: utf-8 -*-
"""冲刺跨 y 轴 v11：★ 已按住 fwd 的情况下，起手后 delay 秒**改向**（不松杆），扫描最佳时刻。

## 为什么这一版（口径纠正 + 一个被忽略的对照）

`steer_mid.py` 的结果里有个我一开始没注意的对照：

```
c3a d=none （完全不推杆）  4 次里有 1 次 |v|峰 2.31
skill3 d=none （不推杆）   4 次全 0.00
```

也就是说 `c3a` 自己就带 v 轴位移，`skill3` 不带。而 `skill3 d=0` 跨轴那次
`dmg=0.1481`（不降反升）、`Δv=2.78` —— **那一次是真正的「跨 y 轴移动攻击」**，
只是复现率只有 1/4。所以现在的问题不是「机制对不对」，是「怎么稳定复现」。

## 关键区别：改向 vs 重新按下

实测（`_pr4.py`，3 轮）：不松杆直接 `move2 → move0 → move4 → move6` 全部立即生效
（dv +1.62~1.70 / −1.48~−1.64 / du −2.26~−2.41）。
而 `_pr3.py`：抬杆后重按只有 6/12。

→ 本版**从推杆到结束绝不 `act1 8`**，起手前先把杆按在 `fwd`，起手后 delay 秒
  只发 `move <d>` 把它**改向**（纯 finger_move，不产生新的 finger_down）。
  扫描 delay ∈ {0.00, 0.03, 0.06, 0.12, 0.20}，每档 6 次，找复现率最高的时刻。

判据：`|Δv| >= 1.0`（跨轴）且 `dmg >= 0.09`（没打空）。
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


def one(ex, act, nm, d, delay, hold_s=1.6, dur=3.0, tgt=1.6, pre_fwd=0.28):
    """d=None → 对照组（一直按 fwd，不改向）。否则起手后 delay 秒把杆改向 d。"""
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

    # ★ 一直按着 fwd，从这一刻到结束绝不 act1 8
    hold(act, fwd, pre_fwd)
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
    t_skill = time.time() - t0
    if d is not None:
        tgt_t = t_skill + delay
        while time.time() - t0 < tgt_t:
            act.send("move %d" % fwd)      # 保持 fwd，不松
            time.sleep(0.02)
        hold(act, d, hold_s)               # 改向 d，只发 move
    else:
        while time.time() - t0 < hold_s + delay:
            act.send("move %d" % fwd)
            time.sleep(0.03)
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "d": d, "delay": delay, "fwd": fwd, "d0": round(dist0, 2),
            "t_skill": round(t_skill, 3), "trace": trace, "dmg": dmg}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3")
    ap.add_argument("--dirs", default="0")
    ap.add_argument("--delays", default="0.0,0.03,0.06,0.12,0.20")
    ap.add_argument("--reps", type=int, default=6)
    a = ap.parse_args()

    AP.yield_panel(12000)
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
            # 对照组
            for _ in range(max(2, a.reps // 2)):
                r, why = one(ex, act, nm, None, 0.0)
                if r:
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    print("  %-6s CTRL        dmg=%-7s |v|峰 %.2f"
                          % (nm, r["dmg"], max(abs(s["v_min"]), abs(s["v_max"]))))
            for ds in a.dirs.split(","):
                d = int(ds)
                for dl in [float(x) for x in a.delays.split(",")]:
                    for _ in range(a.reps):
                        r, why = one(ex, act, nm, d, dl)
                        if not r:
                            bad.append((nm, ds, dl, why))
                            print("  %-6s d=%s dl=%.2f FAIL %s" % (nm, ds, dl, why))
                            continue
                        s = DS.analyse(r)
                        r.update(s)
                        rows.append(r)
                        amp = max(abs(s["v_min"]), abs(s["v_max"]))
                        print("  %-6s d=%-3s dl=%.2f dmg=%-7s |Δv| %.2f %s"
                              % (nm, ds, dl, r["dmg"], amp, "<== 跨轴" if amp >= 1.0 else ""))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 汇总（|Δv|>=1.0 跨轴；dmg>=0.09 命中）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["d"]), r["delay"])].append(r)
    for nm in a.acts.split(","):
        print("  %-6s" % nm)
        ctrl = g.get((nm, "None", 0.0)) or []
        if ctrl:
            amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in ctrl]
            print("    CTRL       跨轴 %d/%d  |Δv| %s"
                  % (sum(1 for v in amps if v >= 1.0), len(ctrl), [round(v, 2) for v in amps]))
        for ds in a.dirs.split(","):
            for dl in [float(x) for x in a.delays.split(",")]:
                xs = g.get((nm, ds, dl)) or []
                if not xs:
                    continue
                amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
                cross = sum(1 for v in amps if v >= 1.0)
                hit = sum(1 for x in xs if (x["dmg"] or 0) >= 0.09)
                dmg = sum(x["dmg"] or 0 for x in xs) / len(xs)
                print("    d=%-3s dl=%.2f  跨轴 %d/%d  命中 %d/%d  均伤 %.3f  |Δv| %s"
                      % (ds, dl, cross, len(xs), hit, len(xs), dmg, [round(v, 2) for v in amps]))
    out = os.path.join(HERE, "..", "models", "steer_redir.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
