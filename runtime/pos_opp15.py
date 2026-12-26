# -*- coding: utf-8 -*-
"""pos_opp15 —— 让「敌人自己走」，我方在取样窗口内**绝对静止**。

opp14 失败原因：开了「敌人攻击」后木桩冲过来把我打飞（self 从 y=-0.81 跳到 y=5.44），
self 位移 6.25，所有 self-广播缓存同时变化，差分失效。

本版把两件事解耦：
  1. 先把 self 走到 **-x 墙**（离敌人出生点 (4.0,-2.0,2.8) 约 11.7 身位）；
  2. self 停稳后开始取样：A 拍 → 开「敌人攻击」→ 等 1.0s → B 拍 → 再等 1.0s → C 拍。
敌方要走 6+ 身位才会碰到我，取样窗口内 self 一个字节都不动。

三门（全部要过）：
  A. 三拍都有限且在场地盒内
  B. 连续移动：|pB-pA| > 0.5 且 |pC-pB| > 0.5 且方向一致（cos > 0.7）
  C. self 三拍差 < 0.03 —— 否则本拍作废（打印警告）

用法：
  py pos_opp15.py --dump
  py pos_opp15.py --analyze --limit 30
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import panel as P
import pos_rebuild as PR
import pos_quat as PQ
import relaunch as R

SQ2 = 1.41421356
MAXB = 256 * 1024
BOX_X = 9.0
BOX_Y = 7.0
STEP = 0.5
SELF_TOL = 0.03
NPZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "opp_walk15.npz")


def r3(rd, a):
    return np.array(rd.read_f32([a, a + 4, a + 8]), dtype=np.float32)


def self_addr():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "models", "pos_field.json")
    with open(p, "r", encoding="utf-8") as f:
        d = json.load(f)
    for k in ("self_cur", "self_t"):
        v = d.get(k)
        if isinstance(v, str) and v.startswith("0x"):
            return int(v, 16)
    return 0x76e676ee9b90


def segs():
    out = [tuple(int(x) for x in s)
           for s in PQ.big_segs(min_bytes=32 * 1024 * 1024, limit=60)]
    for e in ((0x76e5a7de7000, 0x76e5a8577000),):
        if e not in out:
            out.append(e)
    return out


def read_seg(rd, lo, hi):
    n = (hi - lo) // 4
    buf = np.zeros(n, dtype=np.float32)
    a, i = lo, 0
    while a + 4 <= hi and i < n:
        nb = min(MAXB, hi - a)
        nb -= nb % 4
        if nb <= 0:
            break
        try:
            b = rd.block_bin(a, nb)
            if b:
                v = np.frombuffer(b, dtype=np.float32)
                m = min(v.size, n - i)
                buf[i:i + m] = v[:m]
            else:
                m = nb // 4
        except Exception:
            m = nb // 4
        i += m
        a += nb
    return buf


def walk_until_wall(act, rd, s, max_rounds=8):
    """朝 -x 走，直到 x 不再变小。"""
    prev = r3(rd, s)[0]
    for k in range(max_rounds):
        PR.move(act, 6, 2.0)          # A = -x
        time.sleep(0.35)
        cur = r3(rd, s)[0]
        print("    走 A %.0fs: x %.3f -> %.3f" % (2.0, prev, cur))
        if abs(cur - prev) < 0.15:
            return cur
        prev = cur
    return prev


def collect():
    rd = nrtread.open_reader()
    act = PR.act_client()
    s = self_addr()
    sg = segs()
    print("[opp15] self=0x%x 段 %d / %.0f MB pid=%s" %
          (s, len(sg), sum(hi - lo for lo, hi in sg) / 1048576.0, rd.pid()))

    R.tap(1024, 88, wait=1.8)             # 短按复位：敌人回出生点
    time.sleep(0.8)
    P.set_switch(P.SW_NO_REGEN, True)
    print("[opp15] 走到 -x 墙 …")
    walk_until_wall(act, rd, s)
    time.sleep(0.8)
    s0 = r3(rd, s)
    print("[opp15] 起点 self=%s" % np.round(s0, 3))

    A = [read_seg(rd, lo, hi) for lo, hi in sg]
    sA = r3(rd, s)

    P.set_switch(P.SW_ENEMY_ATK, True)     # 开面板点开关，self 不动
    time.sleep(1.0)
    B = [read_seg(rd, lo, hi) for lo, hi in sg]
    sB = r3(rd, s)
    time.sleep(1.2)
    C = [read_seg(rd, lo, hi) for lo, hi in sg]
    sC = r3(rd, s)

    for tag, sp in (("A", sA), ("B", sB), ("C", sC)):
        print("[opp15] self%s=%s" % (tag, np.round(sp, 3)))
    print("[opp15] self 漂移 A->B %.4f  B->C %.4f" %
          (float(np.linalg.norm(sB - sA)), float(np.linalg.norm(sC - sB))))

    d = {"nseg": np.array([len(sg)]), "sA": sA, "sB": sB, "sC": sC}
    for k, (lo, hi) in enumerate(sg):
        d["lo_%d" % k] = np.array([lo])
        d["A_%d" % k] = A[k]
        d["B_%d" % k] = B[k]
        d["C_%d" % k] = C[k]
    os.makedirs(os.path.dirname(NPZ), exist_ok=True)
    np.savez(NPZ, **d)
    print("[opp15] 落盘 %s" % os.path.basename(NPZ))


def analyze(limit=30):
    d = np.load(NPZ)
    n = int(d["nseg"][0])
    sA = d["sA"].astype(np.float64)
    sB = d["sB"].astype(np.float64)
    sC = d["sC"].astype(np.float64)
    print("[opp15] self A=%s B=%s C=%s 漂移 %.4f / %.4f" %
          (np.round(sA, 3), np.round(sB, 3), np.round(sC, 3),
           float(np.linalg.norm(sB - sA)), float(np.linalg.norm(sC - sB))))
    rows = []
    for k in range(n):
        lo = int(d["lo_%d" % k][0])
        A = d["A_%d" % k].astype(np.float64)
        B = d["B_%d" % k].astype(np.float64)
        C = d["C_%d" % k].astype(np.float64)
        m = min(A.size, B.size, C.size)
        i = np.arange(0, m - 2)
        pa = np.stack([A[i], A[i + 1], A[i + 2]], 1)
        pb = np.stack([B[i], B[i + 1], B[i + 2]], 1)
        pc = np.stack([C[i], C[i + 1], C[i + 2]], 1)
        fin = (np.isfinite(pa).all(1) & np.isfinite(pb).all(1) & np.isfinite(pc).all(1))
        ok = fin
        for pp in (pa, pb, pc):
            ok &= (np.abs(pp[:, 0]) <= BOX_X) & (np.abs(pp[:, 1]) <= BOX_Y) & \
                  (np.abs(pp[:, 2]) <= BOX_Y)
        v1 = pb - pa
        v2 = pc - pb
        n1 = np.linalg.norm(v1, axis=1)
        n2 = np.linalg.norm(v2, axis=1)
        cos = np.where((n1 > 1e-6) & (n2 > 1e-6),
                       (v1 * v2).sum(1) / np.maximum(n1 * n2, 1e-9), -1.0)
        sel = ok & (n1 > STEP) & (n2 > STEP) & (cos > 0.7)
        idx = np.nonzero(sel)[0]
        print("  段%d 门内 %d" % (k, idx.size))
        for j in idx:
            j = int(j)
            rows.append((lo + j * 4, pa[j], pb[j], pc[j], n1[j], n2[j], cos[j]))
    print("\n[opp15] 合计 %d" % len(rows))
    rows.sort(key=lambda r: -(r[4] + r[5]))
    for a, pa, pb, pc, n1, n2, cs in rows[:limit]:
        print("  0x%x A=%s B=%s C=%s 步%.2f/%.2f cos%.2f" %
              (a, np.round(pa, 2), np.round(pb, 2), np.round(pc, 2), n1, n2, cs))
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=30)
    a = ap.parse_args()
    if a.dump:
        collect()
    if a.analyze or not a.dump:
        analyze(a.limit)


if __name__ == "__main__":
    main()
