"""S2 候选（val = orbs - 1）的完整周期验证（v27）

orb_seq_all.py 在 2297 MB 匿名段里找到 4 个严格 `[3,2,1,0]` 的槽
（对应 orbs=4,3,2,1 → **val = orbs − 1**，即 0 基索引）：

    0x7da7817f6d40    0x7da7b010c000    0x7da7b01c3628    0x7da8955a3910

它们只是「在 4 个采样点上恰好相同」，还可能是计时器/动画索引。
本脚本跑一个含 **复位回满 / 命中 +1 / 降到 0** 的完整周期来分辨，
每一步都做视觉确认（延续 m11943 的硬约束）。

判定标准（真字段必须全部满足）
  C1 reset → val = 3
  C2 hit   → val 随 orbs 同步 +1
  C3 降到 orbs=0 → val = −1（或饱和在 0）
  C4 邻居上下文像结构体（有 float / tag），不是随机字节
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
CAND = [0x7da7817f6d40, 0x7da7b010c000, 0x7da7b01c3628, 0x7da8955a3910]


def rd1(rd, a):
    try:
        return rd.read_i32([a])[0]
    except Exception:
        return None


def drop(act, want, tries=6.0):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < tries:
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
    for _ in range(6):
        act.send("tap 1")
        time.sleep(1.2)
        ok, n, det = OA.orbs_stable(want, tries=6, gap=0.16)
        if ok:
            return True, n
    return False, F.state()["orbs"]


def show(step, orbs, rd):
    vals = [rd1(rd, a) for a in CAND]
    ok = sum(1 for v in vals if v is not None and v == orbs - 1)
    print("  %-14s orbs=%-2d vals=%-24s 匹配(val==orbs-1) %d/%d"
          % (step, orbs, str(vals), ok, len(CAND)))
    return vals


def ctx(rd, a, n=8):
    """读 a 前后各 n 个 int32，看是不是结构体。"""
    lo = a - n * 4
    vals = []
    for i in range(2 * n + 1):
        vals.append(rd1(rd, lo + i * 4))
    return vals


def main():
    rd = S.reader()
    if rd is None:
        print("!! nrtread 未连")
        return
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    print("=== 邻居上下文（判定 C4）===")
    for a in CAND:
        c = ctx(rd, a)
        print("  0x%-14x  %s" % (a, c))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 起点不是 4 点")
        return
    rows = []
    rows.append(("reset=4", 4, show("reset=4", 4, rd)))          # C1

    for want in (3, 2, 1):
        ok, n = drop(act, want)
        if not ok:
            print("!! 降到 %d 失败（实际 %d）" % (want, n))
            break
        time.sleep(CD_SUB)
        rows.append(("sub=%d" % n, n, show("sub=%d" % n, n, rd)))

    # C3：再降一次到 0
    ok, n = drop(act, 0)
    if ok:
        time.sleep(CD_SUB)
        rows.append(("sub=0", n, show("sub=0", n, rd)))
    else:
        print("   （降到 0 未成功，实际 %d）" % n)

    # C2：命中 +1
    cur = F.state()["orbs"]
    if cur < 4:
        ok, n = hit(act, cur + 1)
        print("   命中 -> %s（实际 %d）" % (ok, n))
        rows.append(("hit=%d" % n, n, show("hit=%d" % n, n, rd)))

    # 复位回满
    R.tap(*P.HUD_RESET, wait=2.0)
    ok, n, _ = OA.orbs_stable(4, tries=18, gap=0.16)
    rows.append(("reset=4", n, show("reset=4", n, rd)))

    print("\n=== 判定汇总 ===")
    for i, a in enumerate(CAND):
        seq = [r[2][i] for r in rows]
        orbs = [r[1] for r in rows]
        exact = sum(1 for v, o in zip(seq, orbs) if v == o - 1)
        print("  0x%-14x vals=%-30s orbs=%-24s 匹配 %d/%d %s"
              % (a, str(seq), str(orbs), exact, len(orbs),
                 "★ 全部对上" if exact == len(orbs) else ""))
    act.close()


if __name__ == "__main__":
    main()
