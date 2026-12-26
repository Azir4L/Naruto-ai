#!/usr/bin/env python
"""
orb_inffire.py —— 利用「无尽火力 = 奥义点开关」做干净的三趟差分。

用户纠正（2026-11-03，关键）
---------------------------
「奥义点不会自动回满，复位和无限火力会使奥义点回满，技能命中会回复一个奥义点。」

实测验证：
  * 无尽火力关 → 静置 22.7 s，orbs 恒为 3（没有任何自动回充）
  * 无尽火力开 → **2.16 s 内 orbs 3 → 4**（确定性、可重复、由我控制）

为什么这条纠正救活了内存定位
---------------------------
此前 15 条内存路线全灭的统一根因是「奥义点会自动回充」——现在知道那是**无限火力
开着**造成的假象。这就意味着以前所有三趟差分（A=4→B=3→C=4）的 C 趟拿到的
根本不是同一内部状态，只有噪声能通过。

现在有了一个**不依赖游戏内自然演化、由我主动触发**的状态迁移：

    orbs=3  --[无尽火力 ON]-->  orbs=4   (2.2 s，强制)
    orbs=4  --[替身消耗 1]  -->  orbs=3   (2.5 s，强制)

三趟：
    A: orbs=3（无尽火力关）
    B: orbs=4（无尽火力刚开）
    C: orbs=3（关掉后按替身消耗 1 点）   ← 必须 a==c 且 b==a+1

真字段必须满足 `a==3 & b==4 & c==3`。全程 < 15 s，中间没有任何自发变化。

用法：
    py orb_inffire.py --arena              # 只扫 fighter 所在段（默认，91 MB）
    py orb_inffire.py --all --max-mb 200
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import panel as P
import nrtnet
import orb_sub_test as T
from orb_full3 import rw_segments, read_seg


def i32(buf):
    return np.frombuffer(buf, dtype='<i4')


def orbs():
    return F.state()["orbs"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-mb", type=int, default=0)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--lua", action="store_true", help="额外要求下一个 int32 == 0（Lua TValue）")
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = rw_segments(pid)
    if not args.all:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
    elif args.max_mb:
        segs = [(l, h) for l, h in segs if (h - l) <= args.max_mb * 1048576]
    total = sum(h - l for l, h in segs) / 1048576.0
    print("pid %s  段 %d 个 / %.1f MB" % (pid, len(segs), total), flush=True)

    act = nrtnet.ActClient()
    try:
        # ---------- 准备：无尽火力关，orbs 调到 3 ----------
        lo_on = P.switch_value(P.SW_INF_FIRE) > 0.05
        if lo_on:
            P.set_switch(P.SW_INF_FIRE, False)
        cur = orbs()
        print("起手 orbs=%d" % cur, flush=True)
        if cur != 3:
            if cur == 4:
                for attempt in range(4):
                    ok = T.sub_spam(act)
                    time.sleep(0.3)
                    cur = orbs()
                    if cur == 3:
                        break
                    print("  替身尝试 %d 失败（orbs=%d）" % (attempt, cur), flush=True)
            if orbs() != 3:
                print("!! 无法把奥义点调到 3（当前 %d）" % orbs())
                return 1

        # ---------- A 趟：orbs=3 ----------
        t0 = time.time()
        A = [read_seg(lo, hi, rd) for lo, hi in segs]
        tA = time.time() - t0
        print("[A] orbs=%d  %.2f s" % (orbs(), tA), flush=True)
        if orbs() != 3:
            print("!! A 趟期间奥义点变了")
            return 1

        # ---------- 无尽火力 ON → orbs=4 ----------
        t0 = time.time()
        P.set_switch(P.SW_INF_FIRE, True)
        while orbs() != 4 and time.time() - t0 < 6:
            time.sleep(0.1)
        if orbs() != 4:
            print("!! 无尽火力没能把点补满（%d）" % orbs())
            return 1
        t0 = time.time()
        B = [read_seg(lo, hi, rd) for lo, hi in segs]
        tB = time.time() - t0
        print("[B] orbs=%d  %.2f s" % (orbs(), tB), flush=True)

        # ---------- 关掉 → 替身消耗 1 → orbs=3 ----------
        P.set_switch(P.SW_INF_FIRE, False)
        got = False
        for attempt in range(4):
            T.sub_spam(act)
            time.sleep(0.3)
            if orbs() == 3:
                got = True
                break
            print("  替身尝试 %d（orbs=%d）" % (attempt, orbs()), flush=True)
        if not got:
            print("!! 回不到 3（当前 %d）" % orbs())
            return 1
        t0 = time.time()
        C = [read_seg(lo, hi, rd) for lo, hi in segs]
        tC = time.time() - t0
        print("[C] orbs=%d  %.2f s   （三趟共 %.1f s）" % (
            orbs(), tC, tA + tB + tC), flush=True)

        # ---------- 收敛 ----------
        final = []
        for si, (lo, hi) in enumerate(segs):
            a, b, c = i32(A[si]), i32(B[si]), i32(C[si])
            n = min(len(a), len(b), len(c))
            a, b, c = a[:n], b[:n], c[:n]
            if args.lua:
                nxt = np.zeros(n, dtype=np.int32)
                nxt[:-1] = a[1:]
                hit = np.nonzero((a == 3) & (b == 4) & (c == 3) & (nxt == 0))[0]
            else:
                hit = np.nonzero((a == 3) & (b == 4) & (c == 3))[0]
            for i in hit:
                final.append((lo + int(i) * 4, 3, 4, 3))

        print("\n=== int32 %d→4→3 候选 %d 个 ===" % (3, len(final)), flush=True)
        for row in final[:args.top]:
            addr = row[0]
            tag = ""
            if abs(addr - sb) < 0x100000:
                tag = "  self%+d" % (addr - sb)
            elif abs(addr - ob) < 0x100000:
                tag = "  opp%+d" % (addr - ob)
            print("   ★ 0x%x   %s%s" % (addr, " → ".join(str(x) for x in row[1:]), tag))
        if len(final) > args.top:
            print("   … 还有 %d 个" % (len(final) - args.top))

        out = os.path.join(HERE, "..", ".cap", "orb_inffire.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            json.dump([list(r) for r in final], f)
        print("\n写出 %s" % out)
        return 0 if final else 1
    finally:
        act.close()
        try:
            P.set_switch(P.SW_INF_FIRE, False)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
