#!/usr/bin/env python
"""
orb_align.py —— 奥义点的「非对齐 + 多字宽」扫描

此前所有扫描都只用 np.frombuffer(buf, dtype=np.int32)，
等于**只在 4 字节边界上找**。如果奥义点字段在
  * 打包结构体里（offset 不是 4 的倍数）
  * 或者根本不是 int32（int16 / int8 / Lua TValue 的 8 字节槽错位）
就永远扫不到。

这里对每个段做 4 个字节偏移 × 3 种字宽 的全组合：

    offset o ∈ {0,1,2,3}
      int8 :  a[i] == v
      int16:  a16[i] == v          (对 o 和 o+1 各一遍)
      int32:  a32[i] == v 且 a32[i+1] == 0     ← Lua 整数 TValue 签名

三趟定值：A(4) → B(3) → C(4)，只留 a==4 & b==3 & c==4。

用法：
    py orb_align.py --arena            # 只扫 fighter 所在段（快）
    py orb_align.py --all --max-mb 200 # 全 rw 段（<=200MB 的段）
    py orb_align.py --arena --lua-only # 要求 next int32==0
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
import orb_sub_test as T
from orb_full3 import rw_segments, read_seg


def cand_offsets(buf, val, lua_only=False):
    """返回 [(byte_addr_offset, width)] —— 该段内所有 == val 的位置。"""
    out = []
    n = len(buf)
    u8 = np.frombuffer(buf, dtype=np.uint8)

    # int8
    out.append((np.nonzero(u8 == val)[0].astype(np.int64), 1))

    # int16（两种对齐）
    for o in (0, 1):
        m = (n - o) // 2
        if m <= 0:
            continue
        a16 = np.frombuffer(buf, dtype='<i2', count=m, offset=o)
        out.append((np.nonzero(a16 == val)[0].astype(np.int64) * 2 + o, 2))

    # int32（四种对齐）
    for o in (0, 1, 2, 3):
        m = (n - o) // 4
        if m < 2:
            continue
        a32 = np.frombuffer(buf, dtype='<i4', count=m, offset=o)
        if lua_only:
            hit = np.nonzero((a32[:-1] == val) & (a32[1:] == 0))[0]
        else:
            hit = np.nonzero(a32 == val)[0]
        out.append((hit.astype(np.int64) * 4 + o, 4))
    return out


def read_at(rd, addrs, width):
    """批量读同一字宽的值（分块，nrtread 单条命令有长度上限）。"""
    if not addrs:
        return np.zeros(0, dtype=np.int64)
    out = []
    for i in range(0, len(addrs), 120):
        part = addrs[i:i + 120]
        vals = rd.read_u32(part)
        if width == 1:
            out.extend(int(v) & 0xFF for v in vals)
        elif width == 2:
            out.extend(int(v) & 0xFFFF for v in vals)
        else:
            out.extend(int(v) & 0xFFFFFFFF for v in vals)
    return np.array(out, dtype=np.int64)


def seg_offsets(buf, val, lua_only=False):
    """返回 {width: np.array(段内字节偏移)} —— 与 cand_offsets 同语义但按宽度合并。"""
    n = len(buf)
    u8 = np.frombuffer(buf, dtype=np.uint8)
    res = {1: np.nonzero(u8 == val)[0].astype(np.int64)}

    a16 = []
    for o in (0, 1):
        m = (n - o) // 2
        if m > 0:
            arr = np.frombuffer(buf, dtype='<i2', count=m, offset=o)
            a16.append(np.nonzero(arr == val)[0].astype(np.int64) * 2 + o)
    res[2] = np.concatenate(a16) if a16 else np.zeros(0, dtype=np.int64)

    a32 = []
    for o in (0, 1, 2, 3):
        m = (n - o) // 4
        if m >= 2:
            arr = np.frombuffer(buf, dtype='<i4', count=m, offset=o)
            if lua_only:
                hit = np.nonzero((arr[:-1] == val) & (arr[1:] == 0))[0]
            else:
                hit = np.nonzero(arr == val)[0]
            a32.append(hit.astype(np.int64) * 4 + o)
    res[4] = np.concatenate(a32) if a32 else np.zeros(0, dtype=np.int64)
    return res


def val_at(buf, off, width):
    n = len(buf)
    if off + width > n:
        return None
    if width == 1:
        return int(np.frombuffer(buf, dtype=np.uint8, count=1, offset=off)[0])
    if width == 2:
        return int(np.frombuffer(buf, dtype='<i2', count=1, offset=off)[0])
    return int(np.frombuffer(buf, dtype='<i4', count=1, offset=off)[0])


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arena", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-mb", type=int, default=0)
    ap.add_argument("--lua-only", action="store_true")
    ap.add_argument("--top", type=int, default=30)
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    pid = int(st["pid"])
    rd = S.reader()
    segs = rw_segments(pid)
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    if args.arena or not args.all:
        segs = [(l, h) for l, h in segs if l <= sb < h or l <= ob < h]
        if not segs:
            print("!! 找不到 fighter 所在段")
            return 1
    else:
        if args.max_mb:
            segs = [(l, h) for l, h in segs if (h - l) <= args.max_mb * 1048576]
    print("pid %s  段 %d 个 / %.1f MB  lua_only=%s" % (
        pid, len(segs), sum(h - l for l, h in segs) / 1048576.0, args.lua_only), flush=True)

    def pass_seg(val):
        """整段重扫一趟：返回 {seg_idx: {width: offsets}}"""
        store = {}
        total = {1: 0, 2: 0, 4: 0}
        for si, (lo, hi) in enumerate(segs):
            buf = read_seg(lo, hi, rd)
            res = seg_offsets(buf, val, args.lua_only)
            keep = {w: a for w, a in res.items() if len(a)}
            if keep:
                store[si] = keep
                for w, a in keep.items():
                    total[w] += len(a)
        return store, total

    R = __import__("relaunch")
    import panel as P

    R.tap(*P.HUD_RESET, wait=1.5)
    lit = F.state()["orbs"]
    print("  复位后亮点 = %d" % lit, flush=True)
    if lit != 4:
        print("!! 不是满点，先修")
        return 1

    t0 = time.time()
    A, na = pass_seg(4)
    print("[A] ==4 候选 int8=%d int16=%d int32=%d  %.1f s  (段命中 %d)" % (
        na[1], na[2], na[4], time.time() - t0, len(A)), flush=True)

    # 打到 3（可能要多轮：受击窗口没撞上就会白点一轮）
    import nrtnet
    act = nrtnet.ActClient()
    lit = 4
    for attempt in range(4):
        st = T.reset_full()
        print("  复位 hp_self=%.3f orbs=%d" % (st["hp_self"], st["orbs"]), flush=True)
        if st["hp_self"] <= 0.5:
            time.sleep(1.0)
            continue
        ok = T.sub_spam(act)
        for _ in range(6):
            lit = F.state()["orbs"]
            if lit == 3:
                break
            time.sleep(0.25)
        print("[B] 第 %d 轮 替身 %s  亮点 = %d" % (attempt, "OK" if ok else "FAIL", lit), flush=True)
        if lit == 3:
            break
    if lit != 3:
        print("!! 没打到 3")
        return 1

    t0 = time.time()
    B, nb = pass_seg(3)
    kept = []
    for si, keep in A.items():
        if si not in B:
            continue
        for w, arr in keep.items():
            if w not in B[si]:
                continue
            inter = np.intersect1d(arr, B[si][w], assume_unique=True)
            if len(inter):
                kept.append((si, w, inter))
    nk = sum(len(x[2]) for x in kept)
    print("   4→3 剩 %d 个  %.1f s" % (nk, time.time() - t0), flush=True)

    # 打回 4
    for _ in range(8):
        P.summon_enemy()
        act.send("tap 1")
        time.sleep(1.4)
        if F.state()["orbs"] == 4:
            break
    lit = F.state()["orbs"]
    print("[C] 亮点 = %d" % lit, flush=True)
    if lit != 4:
        print("!! 没打回 4")
        return 1

    t0 = time.time()
    C, nc = pass_seg(4)
    final = []
    for si, w, inter in kept:
        if si not in C or w not in C[si]:
            continue
        back = np.intersect1d(inter, C[si][w], assume_unique=True)
        lo = segs[si][0]
        for o in back:
            final.append((lo + int(o), int(w)))
    print("   4→3→4 最终 %d 个  %.1f s" % (len(final), time.time() - t0), flush=True)

    print("\n=== 4→3→4 最终 %d 个 ===" % len(final))
    for a, w in final[:args.top]:
        tag = ""
        if abs(a - sb) < 0x100000:
            tag = "  self%+d" % (a - sb)
        elif abs(a - ob) < 0x100000:
            tag = "  opp%+d" % (a - ob)
        print("   ★ 0x%x  w=%d%s" % (a, w, tag))
    if len(final) > args.top:
        print("   … 还有 %d 个" % (len(final) - args.top))

    out = os.path.join(HERE, "..", ".cap", "orb_align.json")
    with open(out, "w") as f:
        json.dump([[a, w] for a, w in final], f)
    print("写出 %s" % out)
    return 0 if final else 1


if __name__ == "__main__":
    sys.exit(main())
