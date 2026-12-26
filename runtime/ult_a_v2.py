"""ult_a 时序验证（v2）：先把敌人拉到贴身，再测「c1c2 命中 → 长按 c2」。

为什么上一版测不出来：判据只看 orbs 变化，而 3 点起手的成功路径是
  c1c2 命中(+1) → 4 点 → 长按 c2 消耗 4 → 0    Δ=-3
失败路径有两类，Δ 都是 0，无法区分：
  a) c1c2 根本没打中（距离太远 / 木桩被击退）→ 没有 +1 → 3 点放不出
  b) 时序不对（长按太早，还没进入 c1c2 的可派生窗口）

所以这一版加两个前置：
  1. `prepare(reset=True, summon=True)` 把敌人拉到身边并回满血
  2. 打之前记录 dist 与敌方 hp；打之后同时报「hp 掉了多少」（证明 c1c2 命中）
     + 「orbs 变了多少」（证明奥义成立）

用法：
  py -u runtime/ult_a_v2.py                # 3 点起手，测 3 个长按延迟
  py -u runtime/ult_a_v2.py --delays 200,400,600
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autoplay as AP      # noqa: E402
import htable as HT        # noqa: E402
import nrtnet              # noqa: E402
import nrtread             # noqa: E402
import orb_mem             # noqa: E402

DEV = {"atk": 0, "s1": 1, "s2": 2, "s3": 3}


def hp_opp():
    rd = nrtread.open_reader()
    pair = HT.read_pair(rd)
    return None if not pair else pair[1]


def burn_to_zero(act, tries=8):
    """把点烧到 0：够 4 点就放 ult_b（直接长按二技能），不够就先补。"""
    for _ in range(tries):
        o = orb_mem.get()
        if o is None or o == 0:
            return o
        if o >= 4:
            act.send("combo %d 900" % DEV["s2"])
            time.sleep(1.9)
        else:
            act.send("act1 10")
            time.sleep(0.75)
    return orb_mem.get()


def fill_to(act, ex, target, tries=30):
    """精确补到 target 点。

    ★ 两个训练场事实（实测）：
      1. 点数上限 4，**满点时命中不再加点**（连打 6 发 skill1，orbs 恒 4）。
      2. skill1 是冲刺型，每发会把自己推远 0.5~3.3 身位，几发之后必然脱靶；
         脱靶就不加点 → 点永远补不上去（这是上一版「起手 1 点」的真因）。
    所以每次补点前都要**先回中/贴近**，命中才有保证。
    """
    for _ in range(tries):
        o = orb_mem.get()
        if o is None or o >= target:
            return o
        # 贴近再打：dist > 1.0 就召唤把对手拉过来
        st = ex.read()
        if st is None:
            return o
        if st["dist"] > 1.0:
            try:
                import panel as P
                P.summon_enemy()
                time.sleep(0.7)
            except Exception:
                pass
        act.send("act1 10")
        time.sleep(0.85)
    return orb_mem.get()


def run_variant(act, delay_ms):
    """c1 短 → 120ms → c2 短（形成 c1c2）→ delay → 长按 c2。"""
    act.send("tap %d" % DEV["s1"])
    time.sleep(0.12)
    act.send("tap %d" % DEV["s2"])
    time.sleep(delay_ms / 1000.0)
    act.send("combo %d 900" % DEV["s2"])


def one(act, ex, start_orbs, delay_ms):
    AP.prepare(act, reset=True, summon=True)
    time.sleep(1.0)

    burn_to_zero(act)
    o0 = fill_to(act, ex, start_orbs)
    if o0 != start_orbs:
        print("    SKIP 起手 %s 点（要 %d，攒不上去 —— skill1 可能没命中）" % (o0, start_orbs))
        return None

    st = ex.read()
    if st is None:
        print("    SKIP 坐标读不到")
        return None
    dist = st["dist"]

    h0 = hp_opp()
    if h0 is None:
        print("    SKIP 血量读不到")
        return None

    run_variant(act, delay_ms)
    time.sleep(1.8)

    o1 = orb_mem.get()
    h1 = hp_opp()
    d_o = None if (o0 is None or o1 is None) else o1 - o0
    d_h = None if (h0 is None or h1 is None) else h0 - h1
    ult_ok = (d_o is not None and d_o <= -3)
    hit_ok = (d_h is not None and d_h > 0.01)
    print("    dist=%.2f  orbs %s->%s (Δ%s)  hp -%.4f  奥义%s  c1c2%s"
          % (dist, o0, o1, d_o, d_h or 0.0,
             "★出" if ult_ok else "没出", "命中" if hit_ok else "没中"))
    return {"dist": round(dist, 3), "o0": o0, "o1": o1, "d_o": d_o,
            "d_h": d_h, "ult_ok": ult_ok, "hit_ok": hit_ok, "delay": delay_ms}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--orbs", type=int, default=3)
    ap.add_argument("--delays", default="200,400,600")
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()

    delays = [int(x) for x in a.delays.split(",") if x.strip()]
    AP.yield_panel(2400)
    act = nrtnet.ActClient()
    ex = AP.Expert(act)
    rows = []
    try:
        for dd in delays:
            for _ in range(a.reps):
                print("  长按延迟 %dms（起手 %d 点）:" % (dd, a.orbs))
                r = one(act, ex, a.orbs, dd)
                if r:
                    rows.append(r)
                time.sleep(0.8)
    finally:
        act.close()

    print("\n=== 汇总 ===")
    for dd in delays:
        rs = [r for r in rows if r["delay"] == dd]
        if not rs:
            continue
        ult = sum(1 for r in rs if r["ult_ok"])
        hit = sum(1 for r in rs if r["hit_ok"])
        print("  %4dms  n=%d  c1c2 命中 %d  奥义成立 %d" % (dd, len(rs), hit, ult))
    good = [dd for dd in delays
            if any(r["delay"] == dd and r["ult_ok"] for r in rows)]
    print("\n能出奥义的延迟:", good or "（一个都没有）")
    return rows


if __name__ == "__main__":
    main()
