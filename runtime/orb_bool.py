#!/usr/bin/env python
"""
orb_bool.py —— 奥义点 = 4 个布尔位（不是 0..4 的计数器）

为什么换假设
------------
此前所有扫描都假设「奥义点是一个 0..4 的整数」，于是找 `==4` 的槽，
再要求它变成 `==3`。fighter 段 91.6 MB 扫了 int8/int16/int32 三种字宽、
四种字节对齐，4→3→4 只剩 2 个巧合命中（低 16 位在 3/4 之间抖，周围是递增小整数）。

如果引擎把 4 颗点存成 **4 个独立布尔/小整数**（`[1,1,1,1]`），
消耗一颗就是 `[1,1,1,0]`，那么：
  * 永远找不到一个单独的 "4"
  * 三趟 4→3→4 的判据天然失效
  * 与视觉「4 颗橙点依次灭」完全吻合

判据（按当前点数 N 生成期望模式）
----------------------------
    orbs=N  →  [1]*N + [0]*(4-N)        （前 N 个亮，后面全灭）
    orbs=0  →  [0,0,0,0]

对 int8 / int16 / int32 三种字宽 × 各自对齐，找连续 4 个元素 == 该模式的位置。
再要求另一侧（self 用，就会与 opp 的不同）……

用法：
    py orb_bool.py --arena          # 只扫 fighter 所在段
    py orb_bool.py --arena --float  # 额外试 float32 的 1.0/0.0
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
import orb_sub_test as T
from orb_full3 import rw_segments, read_seg


def pattern(n):
    return [1] * n + [0] * (4 - n)


def scan_buf(buf, pat):
    """返回 {width: np.array(段内字节偏移)}，元素序列 == pat。"""
    n = len(buf)
    res = {}
    pat = list(pat)

    # int8
    a8 = np.frombuffer(buf, dtype=np.uint8, count=n)
    if len(a8) >= 4:
        ok = np.ones(len(a8) - 3, dtype=bool)
        for k, v in enumerate(pat):
            ok &= (a8[k:k + len(ok)] == v)
        res[1] = np.nonzero(ok)[0].astype(np.int64)

    # int16（对齐 0 / 1）
    hits = []
    for o in (0, 1):
        m = (n - o) // 2
        if m < 4:
            continue
        a = np.frombuffer(buf, dtype='<i2', count=m, offset=o)
        L = len(a) - 3
        ok = np.ones(L, dtype=bool)
        for k, v in enumerate(pat):
            ok &= (a[k:k + L] == v)
        hits.append(np.nonzero(ok)[0].astype(np.int64) * 2 + o)
    res[2] = np.concatenate(hits) if hits else np.zeros(0, dtype=np.int64)

    # int32（对齐 0..3）
    hits = []
    for o in (0, 1, 2, 3):
        m = (n - o) // 4
        if m < 4:
            continue
        a = np.frombuffer(buf, dtype='<i4', count=m, offset=o)
        L = len(a) - 3
        ok = np.ones(L, dtype=bool)
        for k, v in enumerate(pat):
            ok &= (a[k:k + L] == v)
        hits.append(np.nonzero(ok)[0].astype(np.int64) * 4 + o)
    res[4] = np.concatenate(hits) if hits else np.zeros(0, dtype=np.int64)
    return res


def scan_buf_float(buf, n):
    """float32 版：前 n 个 1.0，后面 0.0。"""
    pat = [1.0] * n + [0.0] * (4 - n)
    hits = []
    ln = len(buf)
    for o in (0, 1, 2, 3):
        m = (ln - o) // 4
        if m < 4:
            continue
        a = np.frombuffer(buf, dtype='<f4', count=m, offset=o)
        L = len(a) - 3
        ok = np.ones(L, dtype=bool)
        for k, v in enumerate(pat):
            ok &= (a[k:k + L] == v)
        hits.append(np.nonzero(ok)[0].astype(np.int64) * 4 + o)
    return np.concatenate(hits) if hits else np.zeros(0, dtype=np.int64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-mb", type=int, default=0)
    ap.add_argument("--float", action="store_true")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    segs = rw_segments(pid)
    if args.arena or not args.all:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
        if not segs:
            print("!! 找不到 fighter 所在段")
            return 1
    elif args.max_mb:
        segs = [(l, h) for l, h in segs if (h - l) <= args.max_mb * 1048576]
    print("pid %s  段 %d 个 / %.1f MB" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)

    act = None
    try:
        # ---------- 状态 A：满 4 点 ----------
        R.tap(*P.HUD_RESET, wait=1.5)
        na = F.state()["orbs"]
        print("  [A] 亮点 = %d  模式 %s" % (na, pattern(na)), flush=True)
        if na != 4:
            print("!! 先修到 4 点")
            return 1

        t0 = time.time()
        A = {}
        tot = {1: 0, 2: 0, 4: 0, "f": 0}
        for si, (lo, hi) in enumerate(segs):
            buf = read_seg(lo, hi, rd)
            res = scan_buf(buf, pattern(4))
            if args.float:
                fh = scan_buf_float(buf, 4)
                if len(fh):
                    res["f"] = fh
            keep = {w: a for w, a in res.items() if len(a)}
            if keep:
                A[si] = keep
                for w, a in keep.items():
                    tot[w] = tot.get(w, 0) + len(a)
        print("[A] 模式 [1,1,1,1]：int8=%d int16=%d int32=%d float=%d  %.1f s  段命中 %d" % (
            tot[1], tot[2], tot[4], tot["f"], time.time() - t0, len(A)), flush=True)
        if not A:
            print("!! A 趟 0 候选，假设不成立")
            return 1

        # ---------- 打到 3 ----------
        import nrtnet
        act = nrtnet.ActClient()
        lit = 4
        for attempt in range(4):
            stt = T.reset_full()
            if stt["hp_self"] <= 0.5:
                time.sleep(1.0)
                continue
            ok = T.sub_spam(act)
            for _ in range(6):
                lit = F.state()["orbs"]
                if lit == 3:
                    break
                time.sleep(0.25)
            print("  [B] 第 %d 轮 替身 %s  亮点 = %d" % (attempt, ok, lit), flush=True)
            if lit == 3:
                break
        if lit != 3:
            print("!! 没打到 3")
            return 1

        # ---------- 状态 B：3 点，模式 [1,1,1,0] ----------
        t0 = time.time()
        Bp = pattern(3)
        B = {}
        for si in list(A.keys()):
            lo, hi = segs[si]
            buf = read_seg(lo, hi, rd)
            res = scan_buf(buf, Bp)
            if args.float:
                fh = scan_buf_float(buf, 3)
                if len(fh):
                    res["f"] = fh
            keep = {w: a for w, a in res.items() if len(a)}
            if keep:
                B[si] = keep

        kept = []
        for si, ka in A.items():
            if si not in B:
                continue
            for w, arr in ka.items():
                if w not in B[si]:
                    continue
                inter = np.intersect1d(arr, B[si][w], assume_unique=True)
                if len(inter):
                    kept.append((si, w, inter))
        nk = sum(len(x[2]) for x in kept)
        print("   4→3（模式 [1,1,1,1]→[1,1,1,0]）剩 %d 个  %.1f s" % (nk, time.time() - t0), flush=True)
        if not kept:
            print("!! 模式判据全灭")
            return 1

        # ---------- 打回 4 ----------
        for _ in range(8):
            P.summon_enemy()
            act.send("tap 1")
            time.sleep(1.4)
            if F.state()["orbs"] == 4:
                break
        lit = F.state()["orbs"]
        print("  [C] 亮点 = %d" % lit, flush=True)
        if lit != 4:
            print("!! 没打回 4")
            return 1

        t0 = time.time()
        final = []
        for si, w, inter in kept:
            lo, hi = segs[si]
            buf = read_seg(lo, hi, rd)
            if w == "f":
                back = np.intersect1d(inter, scan_buf_float(buf, 4), assume_unique=True)
            else:
                back = np.intersect1d(inter, scan_buf(buf, pattern(4))[w], assume_unique=True)
            for o in back:
                final.append((lo + int(o), int(w) if w != "f" else 0))
        print("   4→3→4 最终 %d 个  %.1f s" % (len(final), time.time() - t0), flush=True)

        print("\n=== 布尔序列 [1,1,1,1]→[1,1,1,0]→[1,1,1,1]  %d 个 ===" % len(final))
        for a, w in final[:args.top]:
            tag = ""
            if abs(a - sb) < 0x100000:
                tag = "  self%+d" % (a - sb)
            elif abs(a - ob) < 0x100000:
                tag = "  opp%+d" % (a - ob)
            print("   ★ 0x%x  w=%s%s" % (a, w or "f", tag))
        if len(final) > args.top:
            print("   … 还有 %d 个" % (len(final) - args.top))

        out = os.path.join(HERE, "..", ".cap", "orb_bool.json")
        with open(out, "w") as f:
            json.dump([[a, w] for a, w in final], f)
        print("写出 %s" % out)
        return 0 if final else 1
    finally:
        if act:
            act.close()


if __name__ == "__main__":
    sys.exit(main())
