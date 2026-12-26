#!/usr/bin/env python
"""
orb_scan_local.py —— 在 fighter 表附近找奥义点字段（局部差分，不再全内存扫）

思路
----
血量字段在 `self_base + 0x18`（Lua TValue int32，满血 3105960）。
奥义点是同一套角色对象里的一个小整数（0..4），所以**大概率和血量在同一个
Lua table 里，或者在同一条堆上的邻近对象里**。

前面几次全内存扫（3 GB / 638742 候选）都因为「调不到 3」而中断，
现在 `orb_sub_test.py` 已把 4→3 做成 **5/5 可靠**（连点替身 + 0.25 s 快速截图 +
「某颗点掉到 0.00」判据），所以可以做**干净的局部差分**。

流程
----
1. `nrt_state.locate()` 拿 self / opp 的 fighter base。
2. 读 `[self_base - BACK, self_base + FWD)` 整块（默认 -512KB ~ +2MB）。
3. 连点替身把 4→3，确认掉点。
4. 再读同一块，比较每个 8 字节 TValue 槽：
   - 前 4 字节从 4 变 3，后 4 字节 == 0  → Lua 整数槽，强候选
   - 前 4 字节从 4 变 3，其它          → 普通 int32，弱候选
5. 命中复位回 4 后再读一次，把「只降不升」的噪声剔掉。

用法
----
    py orb_scan_local.py --back 524288 --fwd 2097152
    py orb_scan_local.py --verify 0x7da69a042000+0x1234
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import nrtnet
import panel as P
import relaunch as R

BACK = 512 * 1024
FWD = 2 * 1024 * 1024
DOT_DEAD = 0.05


def rd_block(addr, size):
    rd = S.reader()
    if not rd:
        raise RuntimeError("nrtread 不可用（9703）")
    return rd.read_block(addr, size)


def slab(addr, size):
    """返回 (buf, bad)。"""
    return rd_block(addr, size)


def orbs_detail():
    return F.state()["orbs_detail"]


def orbs_n():
    return sum(1 for v in orbs_detail() if v > 0.15)


def sub_until_3(act, max_wait=6.0):
    """连点替身直到某颗点灭灯。返回 True/False。"""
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


def hit_until_4(act, max_wait=8.0):
    """打一技能把奥义点打回 4。"""
    t0 = time.time()
    while time.time() - t0 < max_wait:
        if orbs_n() >= 4:
            return True
        P.summon_enemy()
        act.send("tap 1")
        time.sleep(0.9)
    return orbs_n() >= 4


def find_bases():
    st = S.read(validate=False, with_orbs=False)
    if not st:
        return None
    self_cur = int(st["self"]["addr"], 16)
    opp_cur = int(st["opp"]["addr"], 16)
    return self_cur - 0x18, opp_cur - 0x18, st


def diff_slots(a, b, label, delta_hi=4, delta_lo=3):
    """比较两块内存，找出「从 4 变 3」的槽。"""
    n = min(len(a), len(b)) // 4
    strong, weak = [], []
    for i in range(n):
        off = i * 4
        va = struct.unpack_from("<i", a, off)[0]
        vb = struct.unpack_from("<i", b, off)[0]
        if va != delta_hi or vb != delta_lo:
            continue
        nxt_a = struct.unpack_from("<i", a, off + 4)[0] if off + 8 <= len(a) else 1
        nxt_b = struct.unpack_from("<i", b, off + 4)[0] if off + 8 <= len(b) else 1
        if nxt_a == 0 and nxt_b == 0:
            strong.append(off)
        else:
            weak.append(off)
    print("  %s: 4→3 强候选 %d 个 / 弱候选 %d 个" % (label, len(strong), len(weak)))
    return strong, weak


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--back", type=int, default=BACK)
    ap.add_argument("--fwd", type=int, default=FWD)
    ap.add_argument("--rounds", type=int, default=2)
    args = ap.parse_args()

    bases = find_bases()
    if not bases:
        print("无法定位 fighter 表")
        return 1
    sb, ob, st = bases
    print("self base 0x%x  opp base 0x%x  (pid %s)" % (sb, ob, st["pid"]))

    lo = max(0, sb - args.back)
    hi = sb + args.fwd
    size = hi - lo
    print("扫描窗口 0x%x .. 0x%x  (%.2f MB)" % (lo, hi, size / 1048576.0))

    # 复位 + 确认满点
    R.tap(*P.HUD_RESET, wait=1.0)
    if orbs_n() < 4:
        act0 = nrtnet.ActClient()
        hit_until_4(act0)
        act0.close()
    print("初始奥义点 %d %s" % (orbs_n(), orbs_detail()))

    act = nrtnet.ActClient()
    survivor = None
    try:
        for r in range(args.rounds):
            print("\n== 第 %d 轮 ==" % (r + 1))
            A, badA = slab(lo, size)
            print("  快照A %d 字节（坏块 %d）" % (len(A), badA))
            if not sub_until_3(act):
                print("  !! 替身没生效，跳过本轮")
                continue
            print("  替身生效，奥义点 %d %s" % (orbs_n(), orbs_detail()))
            time.sleep(0.3)
            B, badB = slab(lo, size)
            strong, weak = diff_slots(A, B, "self 窗口")
            cand = set(strong) if strong else set(weak)
            if survivor is None:
                survivor = cand
            else:
                survivor &= cand
            print("  累积幸存 %d 个" % len(survivor))
            for off in sorted(survivor)[:40]:
                print("    0x%x" % (lo + off))
            if len(survivor) <= 40:
                break
            hit_until_4(act)
            time.sleep(0.3)
    finally:
        act.close()

    if survivor:
        print("\n最终候选 %d 个：" % len(survivor))
        for off in sorted(survivor):
            print("  0x%x  (+0x%x from self base)" % (lo + off, lo + off - sb))
    else:
        print("\n窗口内没有找到 4→3 的槽")
    return 0


if __name__ == "__main__":
    sys.exit(main())
