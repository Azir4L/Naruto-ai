"""测五种长按派生动作的实测伤害与射程（给 autoplay.DPS / DEFAULT_RANGE 换真值）。

为什么必须测：`autoplay.DPS` 里 ult_* / c1La / c3La 五项是**占位值**，
`pick_skill()` 按 `(-dps*cover_boost, reach, i, nm)` 排序，占位值会直接
决定模型选不选它 —— 不测就等于让采集器瞎选，采出来的标签也是瞎的。

判据（与 range_cal / dps_table 一致）：
  命中 = 一次动作后，敌人血量在 0~2.2s 内下降 > HIT_EPS(0.0015)
  伤害 = 该窗口内最大降幅占总血量的比例

用法：
  py -u runtime/hold_cal.py                     # 默认 5 个动作 × 4 个距离
  py -u runtime/hold_cal.py --acts 22,24
  py -u runtime/hold_cal.py --ds 0.8,1.6,2.6
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autoplay as AP          # noqa: E402
import htable as HT            # noqa: E402
import nrt_actions as A        # noqa: E402
import nrt_hold as H           # noqa: E402
import nrtnet                  # noqa: E402
import orb_mem                 # noqa: E402

HIT_EPS = 0.0015
SETTLE = 1.2                   # 动作前的静置
WATCH = 2.2                    # 动作后观测窗口


def refill(act, want=4, tries=60):
    """把奥义点打回 want（用 skill1 打木桩，命中即 +1）。"""
    for _ in range(tries):
        o = orb_mem.get()
        if o is not None and o >= want:
            return o
        act.send("act1 10")
        time.sleep(0.75)
    return orb_mem.get()


def hp_now():
    """读敌方血量比例。

    ★ 必须用 `nrtread.open_reader()`（进程内共享实例），**不能** `nrtread.Reader()`。
    设备侧 nrtread 的 accept 是串行的（`serve(c); close(c);`），同一时刻只服务一条
    连接；而 `pos_live.read()`（ex.read() 内部）用的正是共享那个 Reader。这里再开
    一个新连接就会双双卡在 accept 队列里干等，直到 20 s 超时报 `TimeoutError` ——
    实测这会让整个标定脚本 100% 报「准备失败」。
    """
    import nrtread
    rd = nrtread.open_reader()
    pair = HT.read_pair(rd)
    if not pair:
        return None
    return pair[1]


def goto_dist(ex, tgt, tol=0.30, tries=26):
    """走到目标距离。返回实际距离。"""
    d = None
    for _ in range(tries):
        st = ex.read()
        if st is None:
            return None
        d = st["dist"]
        if abs(d - tgt) <= tol:
            return d
        mv = ex.dir_toward(st["self"], st["opp"]) if d > tgt \
            else ex.dir_away(st["self"], st["opp"])
        H.press(ex.act, mv)
        time.sleep(0.12)
        H.press(ex.act, 8)
        time.sleep(0.06)
    return d


def one_trial(ex, act, idx, tgt):
    """单次试打。返回 dict 或 None（准备失败）。"""
    AP.prepare(act, reset=True, summon=True)
    time.sleep(SETTLE)
    if A.is_ult(idx):
        o = refill(act)
        if o is None or o < A.min_orbs(idx):
            return {"act": A.name_of(idx), "d": None, "dmg": 0.0, "hit": False,
                    "why": "orbs 不足(%s)" % o}
    d = goto_dist(ex, tgt)
    if d is None:
        return None
    h0 = hp_now()
    if h0 is None:
        return None
    H.press(act, idx)
    lo, at = h0, None
    t0 = time.time()
    while time.time() - t0 < WATCH:
        time.sleep(0.085)
        h = hp_now()
        if h is None:
            continue
        if h < lo - 1e-5:
            lo = h
            if at is None:
                at = round(time.time() - t0, 2)
    dmg = h0 - lo
    return {"act": A.name_of(idx), "d": round(float(d), 3), "dmg": round(float(dmg), 4),
            "hit": bool(dmg > HIT_EPS), "at": at}


def summarize(rows):
    out = {}
    for r in rows:
        nm = r["act"]
        out.setdefault(nm, []).append(r)
    res = {}
    for nm, rs in out.items():
        ok = [r for r in rs if r.get("d") is not None]
        hs = [r["d"] for r in ok if r["hit"]]
        ms = [r["d"] for r in ok if not r["hit"]]
        res[nm] = {
            "n": len(ok),
            "hits": len(hs),
            "rate": round(len(hs) / len(ok), 3) if ok else None,
            "max_hit": max(hs) if hs else None,
            "min_miss": min(ms) if ms else None,
            "dmg_hit_avg": round(sum(r["dmg"] for r in ok if r["hit"]) / len(hs), 4) if hs else 0.0,
        }
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="22,23,24,25,26")
    ap.add_argument("--ds", default="0.9,1.7,2.6,3.6")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    acts = [int(x) for x in a.acts.split(",") if x.strip()]
    ds = [float(x) for x in a.ds.split(",") if x.strip()]

    AP.yield_panel(2400)
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    AP.prepare(act, reset=True, summon=True)

    rows = []
    try:
        for idx in acts:
            for tgt in ds:
                for _ in range(a.reps):
                    r = one_trial(ex, act, idx, tgt)
                    if r is None:
                        print("  %-7s d=%.1f 准备失败" % (A.name_of(idx), tgt))
                        continue
                    rows.append(r)
                    print("  %-7s d=%-5s dmg=%.4f hit=%-5s at=%s %s"
                          % (r["act"], r["d"], r["dmg"], r["hit"], r.get("at"),
                             r.get("why", "")))
    finally:
        act.close()

    s = summarize(rows)
    print("\n=== 汇总 ===")
    for nm in [A.name_of(i) for i in acts]:
        v = s.get(nm)
        if not v:
            print("  %-7s 无有效样本" % nm)
            continue
        print("  %-7s n=%-3d 命中 %-3d 率 %-5s 最远命中 %-5s 最近脱靶 %-5s 均伤 %.4f"
              % (nm, v["n"], v["hits"], v["rate"], v["max_hit"], v["min_miss"],
                 v["dmg_hit_avg"]))
    p = a.json or os.path.join(HERE, "..", "models", "hold_cal.json")
    json.dump({"rows": rows, "summary": s,
               "t": time.strftime("%Y-%m-%d %H:%M:%S")},
              open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("->", os.path.abspath(p))
    return s


if __name__ == "__main__":
    main()
