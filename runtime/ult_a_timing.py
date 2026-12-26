"""ult_a 的真实时序：3 点时必须「c1c2 命中 → 紧接着长按 c2」才能出奥义。

用户 m38681 原话（2026-11-07）：
  「三个奥义点时想要释放 c1 长按 c2 奥义，得要 c1c2 命中敌方后紧接着长按 c2」

对照当前实现（`HOLD_SPEC[0] = {1, 2, 900, 300, 1}`）：
  tap 1 → 300ms → combo 2 900
  问题：第二个键是**长按**，中间跳过了「c2 短按」这一步，
        所以从来没有形成过 c1c2 连招，3 点时也就永远补不到那 1 点。

要验证的候选时序（都在 3 点起手）：
  v1  tap1 →300→ combo2 900            ← 当前实现，预期失败
  v2  tap1 →120→ tap2 →300→ combo2 900
  v3  tap1 →120→ tap2 →500→ combo2 900
  v4  tap1 →120→ tap2 →700→ combo2 900
  v5  act1 18 (c1c2 连招) →300→ combo2 900
  v6  act1 18 →600→ combo2 900
对照组（4 点起手，验证在点数充足时哪个变体都能出）：
  v1 / v2

用法：
  py -u runtime/ult_a_timing.py --orbs 3
  py -u runtime/ult_a_timing.py --orbs 4 --variants v1,v2
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtnet          # noqa: E402
import orb_mem         # noqa: E402

DEV = {"atk": 0, "s1": 1, "s2": 2, "s3": 3}


def refill(act, want, tries=70):
    """打木桩攒点到 want（skill1 命中 +1 点）。"""
    for _ in range(tries):
        o = orb_mem.get()
        if o is not None and o >= want:
            return o
        act.send("act1 10")
        time.sleep(0.70)
    return orb_mem.get()


def drain(act, tries=6):
    """把点数打到 0：用 ult_b（直接长按二技能，4 点消耗）烧掉。

    注意 refill 只能涨点不能降点，而 ult 需要 4 点才放得出，所以想测
    「3 点起手」必须先到 4 点再烧干净，然后精确补到 3。
    """
    for _ in range(tries):
        o = orb_mem.get()
        if o is None:
            return None
        if o == 0:
            return 0
        if o >= 4:
            act.send("combo %d 900" % DEV["s2"])
            time.sleep(1.8)
        else:
            # 不足 4 点烧不掉，用 skill1 补到 4 再烧
            act.send("act1 10")
            time.sleep(0.70)
    return orb_mem.get()


def fill_to(act, target, tries=40):
    """精确补到 target 点（skill1 命中 +1）。overshoot 时返回实际值由调用方判。"""
    for _ in range(tries):
        o = orb_mem.get()
        if o is None:
            return None
        if o == target:
            return o
        if o > target:
            return o      # 超了，调用方自己决定要不要重来
        act.send("act1 10")
        time.sleep(0.70)
    return orb_mem.get()


VARIANTS = {
    # name: (函数, 说明)
    "v1": lambda a: (a.send("tap %d" % DEV["s1"]), time.sleep(0.300),
                     a.send("combo %d 900" % DEV["s2"])),
    "v2": lambda a: (a.send("tap %d" % DEV["s1"]), time.sleep(0.120),
                     a.send("tap %d" % DEV["s2"]), time.sleep(0.300),
                     a.send("combo %d 900" % DEV["s2"])),
    "v3": lambda a: (a.send("tap %d" % DEV["s1"]), time.sleep(0.120),
                     a.send("tap %d" % DEV["s2"]), time.sleep(0.500),
                     a.send("combo %d 900" % DEV["s2"])),
    "v4": lambda a: (a.send("tap %d" % DEV["s1"]), time.sleep(0.120),
                     a.send("tap %d" % DEV["s2"]), time.sleep(0.700),
                     a.send("combo %d 900" % DEV["s2"])),
    "v5": lambda a: (a.send("act1 18"), time.sleep(0.300),
                     a.send("combo %d 900" % DEV["s2"])),
    "v6": lambda a: (a.send("act1 18"), time.sleep(0.600),
                     a.send("combo %d 900" % DEV["s2"])),
}

DESC = {
    "v1": "tap1 ->300-> combo2 900            （当前实现）",
    "v2": "tap1 ->120-> tap2 ->300-> combo2 900",
    "v3": "tap1 ->120-> tap2 ->500-> combo2 900",
    "v4": "tap1 ->120-> tap2 ->700-> combo2 900",
    "v5": "act1 18(c1c2) ->300-> combo2 900",
    "v6": "act1 18(c1c2) ->600-> combo2 900",
}


def trial(act, name, start_orbs):
    # ★ 先烧到 0 再精确补到目标点：refill 只能涨不能降，之前「起手 3 点」实际
    #   每次都是 4 点（上一轮奥义已把点花光，skill1 又快，一补就满），所以
    #   三条变体全部 orbs 4->4 —— 那不是时序无效，是**测量根本没测到 3 点**。
    drain(act)
    o0 = fill_to(act, start_orbs) if start_orbs else orb_mem.get()
    if o0 is None:
        print("  %-3s %-40s orbs 读不到" % (name, DESC[name]))
        return None
    if start_orbs and o0 != start_orbs:
        print("  %-3s %-40s SKIP (起手 %s 点，要 %s)" % (name, DESC[name], o0, start_orbs))
        return None
    fn = VARIANTS[name]
    fn(act)
    time.sleep(1.8)
    o1 = orb_mem.get()
    d = None if (o0 is None or o1 is None) else o1 - o0
    ok = (d is not None and d <= -3)
    print("  %-3s %-40s orbs %s->%s  Δ=%-4s %s"
          % (name, DESC[name], o0, o1, d, "★出奥义" if ok else "-"))
    return {"variant": name, "o0": o0, "o1": o1, "d": d, "ok": ok}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--orbs", type=int, default=3, help="起手点数")
    ap.add_argument("--variants", default="v1,v2,v3,v4,v5,v6")
    ap.add_argument("--reps", type=int, default=1)
    a = ap.parse_args()

    names = [x.strip() for x in a.variants.split(",") if x.strip()]
    act = nrtnet.ActClient()
    rows = []
    try:
        print("[ult_a] 起手 orbs=%d，变体 %s，各 %d 次" % (a.orbs, names, a.reps))
        for _ in range(a.reps):
            for nm in names:
                r = trial(act, nm, a.orbs)
                if r:
                    rows.append(r)
                time.sleep(0.6)
    finally:
        act.close()

    print("\n=== 汇总（起手 %d 点）===" % a.orbs)
    for nm in names:
        rs = [r for r in rows if r["variant"] == nm]
        if not rs:
            continue
        ok = sum(1 for r in rs if r["ok"])
        print("  %-3s %-40s 成功 %d/%d" % (nm, DESC[nm], ok, len(rs)))
    good = [nm for nm in names if any(r["variant"] == nm and r["ok"] for r in rows)]
    print("\n能出奥义的变体:", good or "（一个都没有）")
    return good


if __name__ == "__main__":
    main()
