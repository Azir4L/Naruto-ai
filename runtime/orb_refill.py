"""追「复位/无尽火力」这条补满路径 —— 找复位时从 3 变 4 的槽。

背景
====
v20 用「替身 −1 / 命中 +1」交替收敛到唯一地址 `0x7da69ceb8108`，
它在 12/15 条因果上完全同步，但：
  - 复位（视觉 4）→ 内存仍是 3
  - 无尽火力开（视觉钉 4）→ 内存仍是 3

→ 说明这个字段只跟「战斗内的增减」，补满走的是另一条写路径（或另一个副本）。

本脚本专门抓补满路径：在 orbs=3 时快照，点复位，**视觉确认 4**，再快照，
取 `A==3 & B==4` 的槽。同时对「无尽火力」做同样的事。

用法
----
    py orb_refill.py --reset       # 抓复位补满
    py orb_refill.py --fire        # 抓无尽火力补满
    py orb_refill.py --both
"""
import argparse
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
SLOT = 4
SUB_BTN = 4


def arena():
    pid = S._pid_int()
    rec = S.load()
    if not rec:
        raise SystemExit("没有 fighter 缓存，先跑 arena.py")
    cur = rec["self_cur"]
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        if a <= cur < b:
            return pid, a, b - a
    raise SystemExit("self_cur 不在 rw 段里")


def read_seg(rd, lo, ln, chunk_mb=32):
    step = chunk_mb * 1048576
    want = ln // SLOT
    out = np.empty(want, dtype=np.int32)
    pos = 0
    while pos < ln:
        n = min(step, ln - pos)
        try:
            buf, bad = rd.read_block(lo + pos, n)
        except Exception:
            buf, bad = b"", n // 262144
        if bad * 262144 > n * 0.5 or len(buf) < n:
            out[pos // SLOT:(pos + n) // SLOT] = 0
        else:
            v = np.frombuffer(buf[:n], dtype=np.int32)
            out[pos // SLOT:pos // SLOT + v.size] = v
        pos += n
    return out


def orbs_stable(expect, tries=16, gap=0.16):
    last = None
    for _ in range(tries):
        n = F.state()["orbs"]
        if n == expect and last == expect:
            return True, n
        last = n
        time.sleep(gap)
    return False, F.state()["orbs"]


def to_three(act):
    """把点打到 3（替身）。"""
    if F.state()["orbs"] == 3:
        return True
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.35)
    before = F.state()["orbs"]
    t0 = time.time()
    while time.time() - t0 < 6.0:
        act.send("tap %d" % SUB_BTN)
        time.sleep(0.07)
        if F.state()["orbs"] < before:
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    ok, n = orbs_stable(3)
    return ok


def one(kind, rd, lo, ln, act, verbose=True):
    """快照 A(orbs=3) → 触发补满 → 快照 B(orbs=4) → 取 3→4 的槽。"""
    if not to_three(act):
        print("  !! 到不了 orbs=3，跳过 %s" % kind)
        return None
    ok, n = orbs_stable(3)
    if not ok:
        print("  !! orbs=3 确认失败（%d）" % n)
        return None
    t0 = time.time()
    A = read_seg(rd, lo, ln)
    tA = time.time() - t0

    if kind == "reset":
        R.tap(*P.HUD_RESET, wait=1.3)
    else:
        P.set_switch(P.SW_INF_FIRE, True)
        time.sleep(0.9)

    ok, n = orbs_stable(4)
    if not ok:
        print("  !! 补满没发生（orbs=%d）→ 本次作废" % n)
        return None

    t0 = time.time()
    B = read_seg(rd, lo, ln)
    tB = time.time() - t0

    keep = (A == 3) & (B == 4)
    idx = np.nonzero(keep)[0]
    if verbose:
        print("  [%s] A(3) 读 %.2fs  B(4) 读 %.2fs  → 3→4 的槽 %d 个"
              % (kind, tA, tB, idx.size))
        for i in idx[:40]:
            print("      ★ 0x%x" % (lo + int(i) * SLOT))

    if kind == "fire":
        P.set_switch(P.SW_INF_FIRE, False)
        time.sleep(0.5)
    return [(lo + int(i) * SLOT) for i in idx]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--fire", action="store_true")
    ap.add_argument("--both", action="store_true")
    args = ap.parse_args()

    kinds = []
    if args.both or args.reset:
        kinds.append("reset")
    if args.both or args.fire:
        kinds.append("fire")

    pid, lo, ln = arena()
    rd = S.reader()
    import nrtnet
    act = nrtnet.ActClient()
    print("[arena] pid=%d  段 0x%x  %.1f MB" % (pid, lo, ln / 1048576))
    out = {}
    try:
        P.set_switch(P.SW_INF_FIRE, False)
        P.set_switch(P.SW_ENEMY_ATK, False)
        for k in kinds:
            rows = one(k, rd, lo, ln, act)
            out[k] = ["0x%x" % a for a in (rows or [])]
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        P.set_switch(P.SW_INF_FIRE, False)
        act.close()

    print("\n=== 汇总 ===")
    for k, v in out.items():
        print("  %-6s %d 个 %s" % (k, len(v), v[:12]))
    os.makedirs(MODELS, exist_ok=True)
    json.dump(out, open(os.path.join(MODELS, "orb_refill.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
