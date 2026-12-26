#!/usr/bin/env python3
"""pos_opp10.py — 敌方实时坐标：击退差分法

核心洞察（前十版全灭后才想清楚）：
  之前所有判据都是「召唤」驱动的 —— 而召唤写的是**落点缓存**（我方能从
  self.x ± offset 算出来，y/z 恒定），真身和缓存一起动，天生分不开。
  **击退**只改真身：木桩被打会后退，但「落点缓存」不会再被写一次。

四态：
  S0  走到 +x 墙，静置                    （基线）
  S1  召唤（血量验证）                     → 敌人落到我身边
  S2  skill1 连打 4 下（血量验证）          → 敌人被击退，我方也被击退
  S3  再打 4 下                            → 敌人继续被推

真身判据（全部满足）：
  ① |S2−S1| > KB_MIN(0.12)      击退有位移
  ② S2 与 S3 都在场地盒内        不是目标点缓存
  ③ 地面距离 < NEAR(3.2)         是贴身被推
  ④ S2 ≠ self_S2（±0.12）       不是我方坐标广播
  ⑤ 三次快照不能三态相同        排除静态锚点

用法：
  py pos_opp10.py --dump      采集并落盘 models/opp_kb.npz
  py pos_opp10.py --analyze   离线分析
"""
import argparse
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import pos_rebuild as PR
import relaunch as R
import panel as P
import htable

SELF_A = 0x76e676ee9b90
NPZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "opp_kb.npz")

MAXB = 256 * 1024
SQ2 = 1.41421356
ARENA_X = 9.0
BOX_Y = 6.5
BOX_Z = 6.5
KB_MIN = 0.12
NEAR = 3.2
CAP = 400000

# 三段：我方段 / 140MB 段 / 敌方 HealthBar 小段
SEGS = [
    (0x76e670000000, 0x76e67c000000),
    (0x76e5a0107000, 0x76e5ae03b000),
    (0x76e5a7de7000, 0x76e5a8577000),
]


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return tuple(float(x) for x in v)


def snap(rd, lo, hi):
    parts = []
    a = lo
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            parts.append(rd.block_bin(a, n))
        except Exception:
            parts.append(b"\x00" * n)
        a += n
    return np.frombuffer(b"".join(parts), dtype="<f4").copy()


def hp_pair():
    hs, ho, raw = htable.read_pair()
    return hs, ho, raw


def summon_ok(tries=4):
    """点面板「改变敌人位置」，用血量判是否真的贴身（血量判不是循环论证）。"""
    for i in range(tries):
        R.tap(*P.OPEN, wait=0.9)
        R.tap(*P.BTN_MOVE_ENEMY, wait=1.3)
        R.tap(*P.CLOSE, wait=0.8)
        time.sleep(0.7)
        _, ho0, _ = hp_pair()
        PR.act.send("act1 10")
        time.sleep(1.15)
        _, ho1, _ = hp_pair()
        if ho1 < ho0 - 0.002:
            print("[opp10] 召唤 try%d  hp_opp %.4f -> %.4f  OK" % (i + 1, ho0, ho1))
            return True
        print("[opp10] 召唤 try%d  hp_opp %.4f -> %.4f  未命中，重试" % (i + 1, ho0, ho1))
    return False


def attack_and_verify(times=4):
    """连打若干次 skill1，返回是否至少命中一次。"""
    _, ho0, _ = hp_pair()
    for _ in range(times):
        PR.act.send("act1 10")
        time.sleep(0.75)
    time.sleep(0.4)
    _, ho1, _ = hp_pair()
    ok = ho1 < ho0 - 0.002
    print("[opp10] 攻击  hp_opp %.4f -> %.4f  %s" % (ho0, ho1, "OK" if ok else "未命中"))
    return ok


def walk_to_plus_x(act, rd):
    for _ in range(6):
        a = r3(rd, SELF_A)
        PR.move(act, 2, 1.2)
        b = r3(rd, SELF_A)
        if abs(b[0] - a[0]) < 0.05:
            break
    return r3(rd, SELF_A)


def collect():
    rd = nrtread.open_reader()
    act = PR.act_client()
    PR.act = act
    sp = walk_to_plus_x(act, rd)
    print("[opp10] 我方靠 +x 墙 self=%s" % (np.round(sp, 3),))

    snaps = {}
    for k, (lo, hi) in enumerate(SEGS):
        snaps["S0_%d" % k] = snap(rd, lo, hi)
        print("[opp10] S0 段%d %d floats" % (k, snaps["S0_%d" % k].size))

    self_s0 = r3(rd, SELF_A)
    if not summon_ok():
        print("[opp10] 召唤全败，退出")
        return 1
    self_s1 = r3(rd, SELF_A)
    for k, (lo, hi) in enumerate(SEGS):
        snaps["S1_%d" % k] = snap(rd, lo, hi)
    attack_and_verify(4)
    self_s2 = r3(rd, SELF_A)
    for k, (lo, hi) in enumerate(SEGS):
        snaps["S2_%d" % k] = snap(rd, lo, hi)
    attack_and_verify(4)
    self_s3 = r3(rd, SELF_A)
    for k, (lo, hi) in enumerate(SEGS):
        snaps["S3_%d" % k] = snap(rd, lo, hi)

    print("[opp10] self S0=%s S1=%s S2=%s S3=%s" % tuple(
        np.round(x, 2).tolist() for x in (self_s0, self_s1, self_s2, self_s3)))
    for k, (lo, hi) in enumerate(SEGS):
        snaps["lo_%d" % k] = np.array([lo], dtype=np.uint64)
    snaps["self_s0"] = np.array(self_s0, dtype=np.float32)
    snaps["self_s1"] = np.array(self_s1, dtype=np.float32)
    snaps["self_s2"] = np.array(self_s2, dtype=np.float32)
    snaps["self_s3"] = np.array(self_s3, dtype=np.float32)
    snaps["nseg"] = np.array([len(SEGS)], dtype=np.int32)
    np.savez_compressed(NPZ, **snaps)
    print("[opp10] 落盘 %s" % NPZ)
    return 0


def analyze(limit=40):
    d = np.load(NPZ)
    nseg = int(d["nseg"][0])
    self_s2 = d["self_s2"].astype(np.float64)
    total = 0
    hits = []
    for k in range(nseg):
        lo = int(d["lo_%d" % k][0])
        A = d["S1_%d" % k]
        B = d["S2_%d" % k]
        C = d["S3_%d" % k]
        n = min(A.size, B.size, C.size)
        i = np.arange(0, n - 2)
        pa = np.stack([A[i], A[i + 1], A[i + 2]], 1).astype(np.float64)
        pb = np.stack([B[i], B[i + 1], B[i + 2]], 1).astype(np.float64)
        pc = np.stack([C[i], C[i + 1], C[i + 2]], 1).astype(np.float64)
        fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1) & np.isfinite(pc).all(1)
        box = ((np.abs(pa) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1)
               & (np.abs(pb) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1)
               & (np.abs(pc) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1))
        dAB = np.linalg.norm(pb - pa, axis=1)
        dBC = np.linalg.norm(pc - pb, axis=1)
        # 地面距离（相对我方 S2）
        du = pb[:, 0] - self_s2[0]
        dv = ((pb[:, 1] - self_s2[1]) + (pb[:, 2] - self_s2[2])) / SQ2
        gd = np.sqrt(du * du + dv * dv)
        near_self = np.linalg.norm(pb - self_s2, axis=1)
        m = fin & box & (dAB > KB_MIN) & (gd < NEAR) & (near_self > 0.12)
        cnt = int(m.sum())
        total += cnt
        print("[opp10] 段%d %d floats  击退门命中 %d" % (k, n, cnt))
        for j in np.nonzero(m)[0]:
            j = int(j)
            hits.append((lo + j * 4, pa[j], pb[j], pc[j], dAB[j], dBC[j], gd[j]))
    print("[opp10] 合计 %d" % total)
    hits.sort(key=lambda t: t[5])
    for a, pa, pb, pc, dAB, dBC, gd in hits[:limit]:
        print("  0x%x A=%s B=%s C=%s  击退%.2f/%.2f 地距%.2f"
              % (a, np.round(pa, 2), np.round(pb, 2), np.round(pc, 2), dAB, dBC, gd))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    if a.dump:
        return collect()
    if a.analyze:
        return analyze(a.limit)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
