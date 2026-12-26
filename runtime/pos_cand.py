# -*- coding: utf-8 -*-
"""对撞墙法给出的 10 个候选做「四向响应 + 传送邻接」双向筛选。

判据（真·世界坐标应当同时满足）：
  1. E/W 只改 x，N/S 只改 z（各向同性，|ΔN| ≈ |ΔE|）
  2. 传送敌人后，敌人落点距该候选 ≈ 0.14（游戏「传送到身边」的固定偏移）
  3. W/S 严格反平行，W/E 严格反平行

用法：
    py pos_cand.py            # 一轮
    py pos_cand.py --no-summon
"""
import sys
import time
import struct
import math

import nrtread
import nrtnet
import nrt_stick as S
import relaunch as R
import panel as P

OPP = 0x780dc780ed18          # 已确认的敌人 Transform 副本（传送后同步）
CANDS = [
    ("A1", 0x780dc780f180),
    ("A2", 0x780dc971a870),
    ("A3", 0x780dc971a8c0),
    ("B1", 0x780dc8817ea0),
    ("B2", 0x780dc9aa5050),
    ("B3", 0x780dca7a23a0),
    ("B4", 0x780dca7a2d90),
    ("B5", 0x780dcab37750),
    ("B6", 0x780dcab377a0),
]
DIRS = [("E", 2), ("W", 6), ("N", 0), ("S", 4)]
HOLD = 0.60
SETTLE = 0.45


def r3(rd, a):
    try:
        b = rd.block_bin(a, 12)
        if len(b) < 12:
            return None
        return struct.unpack("<3f", b[:12])
    except Exception:
        return None


def dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def snap(rd):
    out = {}
    for nm, a in CANDS:
        v = r3(rd, a)
        out[nm] = v
    out["OPP"] = r3(rd, OPP)
    return out


def main():
    no_summon = "--no-summon" in sys.argv
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[cand] pid=%s" % rd.pid())

    R.tap(1024, 88)
    time.sleep(2.0)
    base = snap(rd)
    print("[cand] 复位后读数")
    for nm, _ in CANDS:
        v = base[nm]
        print("   %-3s %s" % (nm, "None" if v is None else "(%8.3f,%8.3f,%8.3f)" % v))

    if not no_summon:
        P.summon_enemy()
        time.sleep(1.3)
        t = snap(rd)
        opp = t["OPP"]
        print("[cand] 传送后 opp=(%.3f,%.3f,%.3f)" % opp)
        print("       各候选距敌距离（真我方应 ≈0.14）")
        for nm, _ in CANDS:
            v = t[nm]
            if v is None:
                print("   %-3s None" % nm)
                continue
            print("   %-3s dist=%.3f   pos=(%8.3f,%8.3f,%8.3f)" % (nm, dist(v, opp), v[0], v[1], v[2]))

    print("[cand] 四向响应（每向 %.2fs，settle %.2fs）" % (HOLD, SETTLE))
    cur = snap(rd)
    table = {nm: [] for nm, _ in CANDS}
    for dn, di in DIRS:
        S.move_dir(act, di, hold=HOLD)
        time.sleep(SETTLE)
        nx = snap(rd)
        for nm, _ in CANDS:
            a, b = cur[nm], nx[nm]
            if a is None or b is None:
                table[nm].append((dn, None))
                continue
            d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            table[nm].append((dn, d))
        cur = nx

    print()
    print("   候选     |dE|     |dW|     |dN|     |dS|   E/W反  N/S反   E轴纯  N轴纯")
    for nm, _ in CANDS:
        m = dict(table[nm])
        if any(v is None for v in m.values()):
            print("   %-4s 读数缺失" % nm)
            continue
        dE, dW, dN, dS = m["E"], m["W"], m["N"], m["S"]
        mE = math.sqrt(sum(x * x for x in dE))
        mW = math.sqrt(sum(x * x for x in dW))
        mN = math.sqrt(sum(x * x for x in dN))
        mS = math.sqrt(sum(x * x for x in dS))

        def anti(u, v):
            mu = math.sqrt(sum(x * x for x in u))
            mv = math.sqrt(sum(x * x for x in v))
            if mu < 1e-6 or mv < 1e-6:
                return float("nan")
            c = sum(u[i] * v[i] for i in range(3)) / (mu * mv)
            return math.degrees(math.acos(max(-1.0, min(1.0, c))))

        def purity(d, axis):
            m2 = sum(x * x for x in d)
            if m2 < 1e-12:
                return float("nan")
            return abs(d[axis]) / math.sqrt(m2)

        print("   %-4s %8.3f %8.3f %8.3f %8.3f  %6.1f %6.1f   %.2f   %.2f"
              % (nm, mE, mW, mN, mS,
                 anti(dE, dW), anti(dN, dS),
                 purity(dE, 0), purity(dN, 2)))


if __name__ == "__main__":
    main()
