# -*- coding: utf-8 -*-
"""`steer_cost.py` —— 冲刺跨轴的**代价**：起手瞬间摇杆朝哪，命中率差多少。

## 由来（用户 m41993）

「如果你想要稍微向上跨y轴释放三技能及其变式，你就要拉住上摇杆的同时释放技能」

前面 v1~v11 都在争"推杆 vs 放技能"的时序，结果自相矛盾（1/4、1/2 复现率）。
把 `steer_abs.py` 和 `steer_mid.py` 的原始行拉出来重排后，矛盾消失了 ——
**决定性变量不是时序，是起手瞬间摇杆指着哪**：

| 起手时摇杆 | 样本 | Δv | 伤害 |
|---|---|---|---|
| 朝敌人（`fwd`） | 12 | 0.00 | 0.117~0.155（全中） |
| 朝北（`d=0`，alive 确认） | 1 | +1.13 | **0.0**（空） |
| 朝南（`d=4`，alive 确认） | 1 | −1.08 | **0.0**（空） |
| 起手后 0.08 s 再推 | 4 | 1/4 给到 2.78 | 全中 0.12~0.155 |
| 起手后 ≥0.6 s 再推 | 9 | 全 0.000 | 全中 |

→ 三件事同时成立：
  1. **摇杆先按住再放技能，冲刺方向就跟着摇杆走**（用户说的是对的）；
  2. 但方向一偏，技能就**打不中**（`dmg 0.0`）—— 因为冲刺带离了判定线；
  3. 起手后再推，0.6 s 之后**完全失效**，0~0.3 s 只有 1/4 能吃到（输入被缓存，
     真正生效要等到 t≈1.0 s 的冲刺段，那时能不能中全看运气）。

## 本实验

只测第 2 点，把它做成可复现的数字：起手时摇杆分别指 `fwd / fwd±1 / fwd±2`，
每档 8 次，同时量「伤害」与「Δv」。判据：
- 命中 = `dmg >= 0.09`
- 跨轴 = `|Δv| >= 0.60`

输出一张「用多少命中换多少位移」的兑换表 —— 这才是能不能进动作空间决策的依据。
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


def hold(act, d, secs, spam=0.03):
    t0 = time.time()
    while time.time() - t0 < secs:
        act.send("move %d" % d)
        time.sleep(spam)


def one(ex, act, nm, k, pre=0.28, hold_s=1.6, dur=3.0, tgt=1.6):
    """k=None → 朝敌人；否则方向 = (fwd + k) % 8。全程不松杆。"""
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
    d = fwd if k is None else (fwd + int(k)) % 8

    hold(act, d, pre)              # ★ 先把杆推向目标方向并按住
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
    H.press(act, AP.NAME_IDX[nm])  # ★ 摇杆按着起手
    hold(act, d, hold_s)           # 继续按住
    th.join()
    act.send("act1 8")
    time.sleep(0.2)
    dmg = None if (h0 is None or hp_min is None) else round(h0 - hp_min, 4)
    return {"act": nm, "k": k, "d": d, "fwd": fwd, "d0": round(dist0, 2),
            "trace": trace, "dmg": dmg}, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="skill3")
    ap.add_argument("--ks", default="none,0,1,2,3,4")
    ap.add_argument("--reps", type=int, default=8)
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
            for ks in a.ks.split(","):
                k = None if ks == "none" else int(ks)
                for _ in range(a.reps):
                    r, why = one(ex, act, nm, k)
                    if not r:
                        bad.append((nm, ks, why))
                        print("  %-6s k=%-5s FAIL %s" % (nm, ks, why))
                        continue
                    s = DS.analyse(r)
                    r.update(s)
                    rows.append(r)
                    amp = max(abs(s["v_min"]), abs(s["v_max"]))
                    print("  %-6s k=%-5s d=%d dmg=%-7s |Δv| %.2f  u %+.2f..%+.2f"
                          % (nm, ks, r["d"], r["dmg"], amp, s["u_min"], s["u_max"]))
    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.resume_panel()

    print("=== 兑换表（命中 dmg>=0.09；跨轴 |Δv|>=0.60）===")
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["act"], str(r["k"]))].append(r)
    for nm in a.acts.split(","):
        print("  %-6s" % nm)
        for ks in a.ks.split(","):
            xs = g.get((nm, ks)) or []
            if not xs:
                continue
            dmg = [x["dmg"] or 0 for x in xs]
            amps = [max(abs(x["v_min"]), abs(x["v_max"])) for x in xs]
            hit = sum(1 for v in dmg if v >= 0.09)
            cross = sum(1 for v in amps if v >= 0.60)
            print("    k=%-5s 命中 %d/%d   跨轴 %d/%d   均伤 %.3f   均|Δv| %.2f"
                  % (ks, hit, len(xs), cross, len(xs),
                     sum(dmg) / len(dmg), sum(amps) / len(amps)))
    out = os.path.join(HERE, "..", "models", "steer_cost.json")
    json.dump({"rows": rows, "fail": bad, "t": time.time()},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", out)


if __name__ == "__main__":
    main()
