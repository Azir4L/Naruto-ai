"""奥义点候选的**完整周期**验证（v25）

orb_counter.py 交出的候选分三类：
  A 类  vals=[4,3,2,1]  → 直接等于点数      例：0x7da77b07bdc0
  B 类  vals=[3,2,1,0]  → 基准 3 + 累减     例：0x7da6fb3fc5b8, 0x7da6fbc7b2b8
  C 类  vals=[0,1,2,3]  → 4 − 计数器        例：0x7da695120358 …
它们可能是真字段，也可能是「恰好在这 4 个采样点上也走 4→3→2→1 的计时器」。
分辨办法：跑一个**含复位回满和命中 +1 的完整周期**，看值能否跟着回弹。

周期（每步都视觉确认）
  reset=4 → sub=3 → sub=2 → hit=3 → hit=4 → 复位=4 → sub=3
只有 A 类能在 hit 时从 2 抬回 3、在复位时回到 4。
"""
import sys
import time

import numpy as np

import fastshot as F
import nrt_state as S
import nrtnet
import orb_arena as OA
import panel as P
import relaunch as R

CD_SUB = 5.2

CAND = [
    # A 类：直接等于点数
    ("A", 0x7da77b07bdc0),
    # B 类：基准 3 + 累减
    ("B", 0x7da6fb3fc5b8),
    ("B", 0x7da6fbc7b2b8),
    # C 类：4 - 计数器
    ("C", 0x7da695120358),
    ("C", 0x7da6952d67d8),
    ("C", 0x7da6953dbb98),
    ("C", 0x7da695648358),
    # 其它可疑
    ("A", 0x7da77afa9b90),
    ("A", 0x7da779862110),
    ("B", 0x7da6ba1ef7c8),
]


def rd1(rd, addr):
    return rd.read_i32([addr])[0]


def drop(act, want):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if F.state()["orbs"] < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.5)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    return ok and got, n


def hit(act, want):
    P.summon_enemy()
    time.sleep(0.4)
    for i in range(6):
        act.send("tap 1")
        time.sleep(1.2)
        ok, n, det = OA.orbs_stable(want, tries=6, gap=0.16)
        if ok:
            return True, n
    return False, F.state()["orbs"]


def snap(rd):
    out = {}
    for tag, a in CAND:
        try:
            out[a] = rd1(rd, a)
        except Exception:
            out[a] = None
    return out


def show(step, orbs, s):
    cells = []
    for tag, a in CAND:
        v = s.get(a)
        cells.append("%s" % v)
    print("  %-12s orbs=%d   %s" % (step, orbs, " ".join("%6s" % c for c in cells)))


def main():
    rd = S.reader()
    if rd is None:
        print("!! nrtread 未连接")
        return
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    print("候选表：")
    for i, (tag, a) in enumerate(CAND):
        print("  #%d %s 0x%x" % (i, tag, a))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 起点不是 4 点")
        return
    rows = []
    s = snap(rd)
    show("reset=4", 4, s)
    rows.append((4, s))

    for want in (3, 2):
        ok, n = drop(act, want)
        if not ok:
            print("!! 降到 %d 失败（实际 %d）" % (want, n))
            return
        time.sleep(CD_SUB)
        s = snap(rd)
        show("sub=%d" % want, n, s)
        rows.append((n, s))

    # 命中 +1
    ok, n = hit(act, 3)
    print("   命中 -> %s（实际 %d）" % (ok, n))
    s = snap(rd)
    show("hit=%d" % n, n, s)
    rows.append((n, s))

    ok, n = hit(act, 4)
    print("   命中 -> %s（实际 %d）" % (ok, n))
    s = snap(rd)
    show("hit=%d" % n, n, s)
    rows.append((n, s))

    # 复位回满
    R.tap(*P.HUD_RESET, wait=2.0)
    okr, n, _ = OA.orbs_stable(4, tries=18, gap=0.16)
    s = snap(rd)
    show("reset=4", n, s)
    rows.append((n, s))

    # 再降一次确认可重复
    ok, n = drop(act, 3)
    if ok:
        time.sleep(CD_SUB)
        s = snap(rd)
        show("sub=%d" % n, n, s)
        rows.append((n, s))

    print("\n=== 判定（真字段要求在 4/3/2/3/4/4/3 全部对上）===")
    for tag, a in CAND:
        vals = [r[1].get(a) for r in rows]
        orbs = [r[0] for r in rows]
        exact = sum(1 for v, o in zip(vals, orbs) if v == o)
        variant = sum(1 for v, o in zip(vals, orbs)
                      if v is not None and (v == o or v == o - 3 or v == 4 - o))
        print("  %s 0x%-14x vals=%-34s orbs=%-22s 精确%d/%d 变体%d/%d"
              % (tag, a, vals, orbs, exact, len(orbs), variant, len(orbs)))
    act.close()


if __name__ == "__main__":
    main()
