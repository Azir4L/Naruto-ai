#!/usr/bin/env python
"""
orb_seg_scan.py —— 只扫「fighter 表所在的那一个 rw 段」，用 Lua 整数签名锁奥义点

为什么只扫这一段
----------------
实测（2026-11-03，pid 2098）self / opp 的 fighter table **落在同一个 153 MB 匿名 rw 段**
`0x7da690d3a000-0x7da69a67a000`。这一整段就是 Lua 的堆 arena —— 玩家状态全在里面。
全 rw 段是 2869 MB（1838 段），扫全量又慢又容易被打断；只扫这 153 MB 只要 ~8 s/趟。

判据（xLua 整数 TValue）
------------------------
`[int32 value][int32 0]` —— 血量字段 `base+0x18` 就是这个布局（满血 3105960，高 4 字节 0）。
奥义点若同源，必须满足 `v==4 && next==0`。

收敛
----
    A: 4  → 收集所有 `v==4 && next==0`
    用替身 4→3（orb_sub_test 已验证 5/5 可靠）
    B: 只验 A 的地址 `v==3`
    命中把点打回 4，再验回 `v==4`（排除「只降不升」的噪声）

用法
----
    py orb_seg_scan.py --rounds 2
    py orb_seg_scan.py --wide      # 判据放宽成「任何 int32 4→3」，看是否根本没有
"""
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import nrtnet
import panel as P
import relaunch as R

CHUNK = 256 * 1024
DOT_DEAD = 0.05


def seg_of(addr):
    pid = int(S._pid_int())
    out = R.su("cat /proc/%d/maps" % pid).stdout
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or not p[1].startswith("rw"):
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if lo <= addr < hi:
            return lo, hi
    return None


def read_seg(lo, hi, rd):
    """顺序读整段，返回 bytearray。"""
    buf = bytearray(hi - lo)
    off = 0
    t0 = time.time()
    while off < hi - lo:
        n = min(CHUNK, hi - lo - off)
        try:
            b, bad = rd.read_block(lo + off, n)
        except Exception:
            b, bad = b"", n
        if len(b) < n:
            buf[off:off + len(b)] = b
        else:
            buf[off:off + n] = b
        off += n
    return buf, round(time.time() - t0, 2)


def find_int_slots(buf, value):
    """找所有 `int32==value && next int32==0` 的位置（Lua 整数 TValue）。"""
    a = np.frombuffer(bytes(buf), dtype=np.int32)
    if len(a) < 2:
        return np.array([], dtype=np.int64)
    hit = np.nonzero((a[:-1] == value) & (a[1:] == 0))[0]
    return hit.astype(np.int64) * 4


def check_vals(rd, lo, offs, want):
    """批量验证 offs 处的值是否 == want。"""
    keep = []
    for i in range(0, len(offs), 400):
        chunk = offs[i:i + 400]
        addrs = [lo + o for o in chunk]
        try:
            vals = rd.read_i32(addrs)
        except Exception:
            continue
        for o, v in zip(chunk, vals):
            if v == want:
                keep.append(int(o))
    return keep


def orbs_detail():
    return F.state()["orbs_detail"]


def orbs_n():
    return sum(1 for v in orbs_detail() if v > 0.15)


def sub_until_3(act, max_wait=6.0):
    P.set_switch(P.SW_ENEMY_ATK, True)
    t0 = time.time()
    try:
        n = 0
        while time.time() - t0 < max_wait:
            act.send("tap 4")
            n += 1
            time.sleep(0.05)
            if n % 2 == 0 and any(v < DOT_DEAD for v in orbs_detail()):
                return True
        return False
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)


def hit_until_4(act, max_wait=10.0):
    t0 = time.time()
    while time.time() - t0 < max_wait:
        if orbs_n() >= 4:
            return True
        P.summon_enemy()
        act.send("tap 1")
        time.sleep(0.9)
    return orbs_n() >= 4


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--wide", action="store_true",
                    help="判据放宽：任何 int32 4→3 都算（诊断用）")
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("无法读状态")
        return 1
    kb = int(st["self"]["addr"], 16) - 0x18
    seg = seg_of(kb)
    if not seg:
        print("找不到 self base 所在的 rw 段")
        return 1
    lo, hi = seg
    print("self base 0x%x  →  段 0x%x-0x%x  (%.1f MB)  pid %s" % (
        kb, lo, hi, (hi - lo) / 1048576.0, st["pid"]))

    rd = S.reader()
    if not rd:
        print("nrtread 不可用")
        return 1

    R.tap(*P.HUD_RESET, wait=1.0)
    if orbs_n() < 4:
        a0 = nrtnet.ActClient()
        hit_until_4(a0)
        a0.close()
    print("初始奥义点 %d %s" % (orbs_n(), orbs_detail()))

    act = nrtnet.ActClient()
    try:
        print("\n[1] 读整段 …")
        buf, dt = read_seg(lo, hi, rd)
        print("    %d 字节  %.1f MB  %.2f s  (%.1f MB/s)" % (
            len(buf), len(buf) / 1048576.0, dt, len(buf) / 1048576.0 / max(dt, 1e-6)))

        if args.wide:
            a = np.frombuffer(bytes(buf), dtype=np.int32)
            cand = np.nonzero(a[:-1] == 4)[0] * 4
            print("    wide: int32==4 共 %d 处" % len(cand))
            cand = check_vals(rd, lo, list(cand), 4)
        else:
            cand = find_int_slots(buf, 4)
            print("    Lua 整数槽 ==4 共 %d 处" % len(cand))

        print("\n[2] 替身 4→3 …")
        if not sub_until_3(act):
            print("    !! 替身没生效")
            return 1
        print("    奥义点 %d %s" % (orbs_n(), orbs_detail()))
        time.sleep(0.35)
        cand3 = check_vals(rd, lo, list(cand), 3)
        print("    变成 3 的：%d 个" % len(cand3))
        for o in cand3[:50]:
            print("      0x%x   (+0x%x from self base)" % (lo + o, lo + o - kb))

        if not cand3:
            print("\n结论：本段内没有奥义点字段（Lua 整数签名不符）")
            return 0

        print("\n[3] 打回 4 …")
        if not hit_until_4(act):
            print("    !! 打不回 4")
            return 1
        print("    奥义点 %d" % orbs_n())
        time.sleep(0.35)
        back = check_vals(rd, lo, cand3, 4)
        print("    回到 4 的：%d 个  ← 这是强候选" % len(back))
        for o in back:
            print("      ★ 0x%x   (+0x%x from self base)" % (lo + o, lo + o - kb))
        return 0
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
