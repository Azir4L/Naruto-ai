#!/usr/bin/env python
"""
orb_hit.py —— 用「技能命中 +1 奥义点」做无面板污染的差分。

用户给的权威语义（2026-11-03）
-----------------------------
「奥义点不会自动回满，复位和无限火力会使奥义点回满，技能命中会回复一个奥义点。」

为什么换成「命中」这条过渡
-------------------------
用无尽火力切换（`orb_inffire.py`）做三趟，验证过：
  * 无尽火力关 → 静置 22.7 s 恒为 3（确认没有自动回充）
  * 无尽火力开 → 2.16 s 内 3 → 4（可控、确定）
但 `orb_diag2.py` 显示切换那一刻段内**上万槽变动、1642 种变化对**，
`int32 3→4` 一个都没有 —— 因为开面板本身就把整个 Lua 堆搅动了，
差分被面板 UI 的重建噪声彻底淹掉。

「命中 +1」这条路只要**不在 A/B 之间开面板**：
    1. 先把点调到 3
    2. **在 A 快照之前**把敌人召唤过来（面板动作提前做完）
    3. A 快照（此时段内是静止的）
    4. 点一技能命中 → 奥义点 3 → 4（唯一变化）
    5. B 快照
→ A→B 之间没有任何 UI 重建，信噪比高几个数量级。

用法：
    py orb_hit.py --arena          # fighter 段（91 MB，1.5 s/趟）
    py orb_hit.py --all            # 全部 rw 段（~2.8 GB，~43 s/趟）
    py orb_hit.py --arena --i64    # 同时看 int64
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--i64", action="store_true")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = rw_segments(pid)
    if not args.all:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
    print("pid %s  段 %d / %.1f MB" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    act = nrtnet.ActClient()
    try:
        # ---- 0. 关掉无尽火力（否则它会把点锁在 4）----
        if P.switch_value(P.SW_INF_FIRE) > 0.05:
            P.set_switch(P.SW_INF_FIRE, False)

        # ---- 1. 把点调到 3 ----
        print("起手 orbs=%d" % F.state()["orbs"], flush=True)
        if F.state()["orbs"] == 4:
            for a in range(4):
                T.sub_spam(act)
                time.sleep(0.3)
                if F.state()["orbs"] == 3:
                    break
        if F.state()["orbs"] != 3:
            print("!! 调不到 3")
            return 1

        # ---- 2. A 快照【之前】就把敌人拉过来，避免面板污染 ----
        P.summon_enemy()
        time.sleep(0.8)
        if F.state()["orbs"] != 3:
            print("  召唤后 orbs=%d，重调" % F.state()["orbs"], flush=True)
            return 1

        # ---- 3. A 快照 ----
        t0 = time.time()
        A = [read_seg(lo, hi, rd) for lo, hi in segs]
        print("[A] orbs=%d  %.2f s" % (F.state()["orbs"], time.time() - t0), flush=True)
        if F.state()["orbs"] != 3:
            print("!! A 趟期间奥义点变了")
            return 1

        # ---- 4. 命中：点一技能，等到血量真的掉 ----
        before = S.read(validate=False, with_orbs=False)
        hp0 = before["opp"]["ratio"] if before else 1.0
        got = False
        for k in range(5):
            act.send("tap 1")           # 1 = 一技能
            t0 = time.time()
            while time.time() - t0 < 1.6:
                r = S.read(validate=False, with_orbs=False)
                if r and (hp0 - r["opp"]["ratio"]) > 1e-4:
                    got = True
                    break
                time.sleep(0.02)
            if got:
                break
        if not got:
            print("!! 没打中")
            return 1
        time.sleep(0.35)
        o1 = F.state()["orbs"]
        print("[命中] orbs %d → %d" % (3, o1), flush=True)
        if o1 != 4:
            print("!! 命中没给到 4 点（%d）" % o1)
            return 1

        # ---- 5. B 快照 ----
        t0 = time.time()
        B = [read_seg(lo, hi, rd) for lo, hi in segs]
        print("[B] orbs=%d  %.2f s" % (F.state()["orbs"], time.time() - t0), flush=True)

        # ---- 6. 收敛 ----
        res32, res64 = [], []
        for si, (lo, hi) in enumerate(segs):
            a32 = np.frombuffer(A[si], dtype='<i4')
            b32 = np.frombuffer(B[si], dtype='<i4')
            n = min(len(a32), len(b32))
            idx = np.nonzero((a32[:n] == 3) & (b32[:n] == 4))[0]
            for i in idx:
                res32.append(lo + int(i) * 4)
            if args.i64:
                a64 = np.frombuffer(A[si][:len(A[si]) // 8 * 8], dtype='<i8')
                b64 = np.frombuffer(B[si][:len(B[si]) // 8 * 8], dtype='<i8')
                m = min(len(a64), len(b64))
                j = np.nonzero((a64[:m] == 3) & (b64[:m] == 4))[0]
                for k in j:
                    res64.append(lo + int(k) * 8)

        print("\n=== int32 3→4 候选 %d 个 ===" % len(res32), flush=True)
        for addr in res32[:args.top]:
            tag = ""
            if abs(addr - sb) < 0x100000:
                tag = "  self%+d" % (addr - sb)
            elif abs(addr - ob) < 0x100000:
                tag = "  opp%+d" % (addr - ob)
            print("   ★ 0x%x%s" % (addr, tag))
        if len(res32) > args.top:
            print("   … 还有 %d" % (len(res32) - args.top))
        if args.i64:
            print("\n=== int64 3→4 候选 %d 个 ===" % len(res64))
            for addr in res64[:args.top]:
                print("   ★ 0x%x" % addr)

        out = os.path.join(HERE, "..", ".cap", "orb_hit.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            json.dump({"i32": res32, "i64": res64}, f)
        print("\n写出 %s" % out)
        return 0 if (res32 or res64) else 1
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
