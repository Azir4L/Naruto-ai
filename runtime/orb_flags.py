#!/usr/bin/env python
"""
orb_flags.py —— 把奥义点当「N 个布尔位」验证：4→3→2→1→0 阶梯

思路
----
`orb_cycle.py` 的字节级四趟差分里，除了成片的渲染缓冲（`04>03` 连续上百字节），
还有一批**孤立单字节**恰好是 `01>00` / `00>01` —— 这正是「某颗点亮/灭」的形态。

如果奥义点是 4 个布尔位，那么：
  orbs=4 → [1,1,1,1]
  orbs=3 → [1,1,1,0]
  orbs=2 → [1,1,0,0]
  ...
于是「第 k 颗点」的位应当满足 `v == 1 iff orbs >= k`。

验证方法
--------
在**一局之内**把奥义点从 4 一路打到 0（每次替身消耗 1 点，用 `sub_spam`），
每一档读一遍全部候选字节，最后只留满足上面阶梯关系的地址。
这样一次就能把「跟动画/计时器/随机抖动」的全筛掉。

用法：
    py orb_flags.py --arena
    py orb_flags.py --from-json ../.cap/orb_cycle.json   # 复用上一轮的候选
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
import relaunch as R
import nrtnet
import orb_sub_test as T
from orb_full3 import rw_segments, read_seg


def single_bytes(segs, rd):
    """一轮 4→3 字节差分，只保留「孤立单字节」变化（排除 >=8 字节连续变化的渲染缓冲）。"""
    R.tap(*P.HUD_RESET, wait=1.5)
    if F.state()["orbs"] != 4:
        return None
    A = [read_seg(lo, hi, rd) for lo, hi in segs]

    act = nrtnet.ActClient()
    try:
        if not T.sub_spam(act)[0]:
            return None
        for _ in range(6):
            if F.state()["orbs"] == 3:
                break
            time.sleep(0.25)
        if F.state()["orbs"] != 3:
            return None
        B = [read_seg(lo, hi, rd) for lo, hi in segs]
    finally:
        act.close()

    out = []
    for si, (lo, hi) in enumerate(segs):
        a = np.frombuffer(A[si], dtype=np.uint8)
        b = np.frombuffer(B[si], dtype=np.uint8)
        diff = a != b
        if not diff.any():
            continue
        idx = np.nonzero(diff)[0]
        # 找连续块，只留长度 <= 3 的孤立块
        st = 0
        for k in range(1, len(idx) + 1):
            if k == len(idx) or idx[k] - idx[k - 1] > 4:
                blk = idx[st:k]
                st = k
                if len(blk) <= 3:
                    for o in blk:
                        out.append((lo + int(o), int(a[o]), int(b[o])))
    return out


def drive_down(act, target):
    """从当前点数往下打到 target（每次替身 -1）。"""
    for _ in range(8):
        cur = F.state()["orbs"]
        if cur <= target:
            return cur
        st = F.state()
        if st["hp_self"] <= 0.15:
            return -1
        T.sub_spam(act)
        for _ in range(6):
            if F.state()["orbs"] < cur:
                break
            time.sleep(0.25)
    return F.state()["orbs"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--from-json")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = rw_segments(pid)
    if args.arena or not args.from_json:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
    print("pid %s  段 %d 个 / %.1f MB" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    if args.from_json:
        with open(args.from_json) as f:
            raw = json.load(f)
        cands = [(int(a), None, None) for a, _n in raw]
        print("从 %s 载入 %d 个候选" % (args.from_json, len(cands)), flush=True)
    else:
        print("  正在做 4→3 字节差分挑孤立单字节 …", flush=True)
        cands = single_bytes(segs, rd)
        if not cands:
            print("!! 没拿到候选")
            return 1
        print("  孤立单字节候选 %d 个" % len(cands), flush=True)

    addrs = [a for a, _va, _vb in cands]

    def read_all():
        out = []
        for i in range(0, len(addrs), 120):
            part = addrs[i:i + 120]
            out.extend(int(v) & 0xFF for v in rd.read_u32(part))
        return out

    act = nrtnet.ActClient()
    ladder = {}
    try:
        R.tap(*P.HUD_RESET, wait=1.5)
        n = F.state()["orbs"]
        print("  起手 orbs=%d" % n, flush=True)
        if n != 4:
            print("!! 起手不是 4")
            return 1
        for target in (4, 3, 2, 1, 0):
            cur = drive_down(act, target)
            if cur < 0:
                print("  !! 血量不够，停在 orbs=%d" % F.state()["orbs"])
                break
            vals = read_all()
            ladder[cur] = vals
            print("  orbs=%d  采样 %d 个字节" % (cur, len(vals)), flush=True)
            time.sleep(0.3)
    finally:
        act.close()

    levels = sorted(ladder.keys(), reverse=True)
    print("\n拿到档位 %s" % levels)
    if len(levels) < 3:
        print("!! 档位不足，无法判定")
        return 1

    # 判据 A：v == orbs（直接计数器）
    exact = [a for i, a in enumerate(addrs)
             if all(ladder[k][i] == k for k in levels)]
    # 判据 B：第 k 颗点的位，v==1 iff orbs>=k
    flags = []
    for k in range(1, 5):
        for i, a in enumerate(addrs):
            if all((ladder[o][i] == 1) == (o >= k) for o in levels):
                flags.append((k, a))

    print("\n=== 判据 A：字节值 == 奥义点数 (%d 个) ===" % len(exact))
    for a in exact[:args.top]:
        tag = ""
        if abs(a - sb) < 0x100000:
            tag = "  self%+d" % (a - sb)
        elif abs(a - ob) < 0x100000:
            tag = "  opp%+d" % (a - ob)
        print("   ★★ 0x%x  %s%s" % (a, "/".join(str(ladder[k][addrs.index(a)]) for k in levels), tag))

    print("\n=== 判据 B：第 k 颗点的布尔位 (%d 个) ===" % len(flags))
    for k, a in flags[:args.top]:
        i = addrs.index(a)
        seq = "".join(str(ladder[o][i]) for o in levels)
        print("   ★ 0x%x  第%d颗  %s(档 %s)" % (a, k, seq, levels))

    out = os.path.join(HERE, "..", ".cap", "orb_flags.json")
    with open(out, "w") as f:
        json.dump({"exact": exact, "flags": [[k, a] for k, a in flags],
                   "levels": levels}, f)
    print("\n写出 %s" % out)
    return 0 if (exact or flags) else 1


if __name__ == "__main__":
    sys.exit(main())
