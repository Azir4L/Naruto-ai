#!/usr/bin/env python3
"""pos_opp12.py — 敌方实时坐标：从敌方 HealthBar 出发的指针图 BFS + 召唤差分

前十版的共同失败原因：一直在「我方坐标附近」或「大段全扫」里找，而那里全是
self 广播缓存 / 落点缓存。本版换路子 —— **从敌方 HealthBar 对象出发爬指针图**，
只在「敌人自己的对象图可达内存」里找位置三元组。

已知锚点：
  敌方 HealthBar = 0x76e5a82dc160   （+0x18=cur, +0x20=max，满血 3105960）
  我方 HealthBar = 0x76e5ac236160

流程：
  1. 从敌方 HealthBar 出发做 BFS（深度 <= 3，每对象读 0x200 字节，指针判据
     `0x1000000000 < q < 0x800000000000` 且已映射）
  2. 收集可达对象集合 OBJ
  3. 对每个 obj 的 [obj, obj+0x200) 读成 float，枚举三元组
  4. S0（静置）快照 → 召唤（血量验证）→ S1 快照
  5. 判据：|S1−S0| > 1.0 且 S1 在场地盒内 且 地面距离 < 3.5
     **BFS 可达 = 敌人相关内存**，这里的召唤跳变才可能是真身

用法：py pos_opp12.py --dump / --analyze
"""
import argparse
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

HP_OPP = 0x76e5a82dc160
NPZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "opp_bfs12.npz")

MAXB = 256 * 1024
SQ2 = 1.41421356
ARENA_X = 8.6
BOX_Y = 8.0
BOX_Z = 8.0
JUMP = 1.0
NEAR = 3.5
WIN = 0x200          # 每对象扫描窗口
MAX_OBJ = 3000


def is_ptr(q):
    return 0x1000000000 < q < 0x800000000000


def read_u64(rd, addrs):
    """批量读 u64（走 block_bin，每对象一次 RPC 更省）。"""
    out = []
    for a in addrs:
        try:
            b = rd.block_bin(a, 8)
            out.append(int(np.frombuffer(b, dtype="<u8")[0]))
        except Exception:
            out.append(0)
    return out


def bfs(rd, root, depth=3):
    seen = {}
    frontier = [(root, 0)]
    while frontier:
        addr, d = frontier.pop(0)
        if addr in seen or len(seen) >= MAX_OBJ:
            continue
        try:
            raw = rd.block_bin(addr, WIN)
        except Exception:
            seen[addr] = (d, None)
            continue
        seen[addr] = (d, raw)
        if d >= depth:
            continue
        qs = np.frombuffer(raw[: WIN // 8 * 8], dtype="<u8")
        for q in qs:
            q = int(q)
            if is_ptr(q) and q not in seen:
                frontier.append((q, d + 1))
    return seen


def hp_pair():
    hs, ho, raw = htable.read_pair()
    return hs, ho, raw


def summon_ok(tries=4):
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
            print("[opp12] 召唤 try%d  hp_opp %.4f -> %.4f  OK" % (i + 1, ho0, ho1))
            return True
        print("[opp12] 召唤 try%d  %.4f -> %.4f 未命中，重试" % (i + 1, ho0, ho1))
    return False


def wins_of(seen, s, pad=0x200):
    """把可达地址聚成 [(lo, hi)] 窗口，合并重叠。"""
    base = sorted(seen.keys())
    spans = [(a, a + pad) for a in base]
    merged = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    total = sum(h - l for l, h in merged)
    print("[opp12] 可达对象 %d 个 → 合并成 %d 个窗口 / %.1f MB"
          % (len(base), len(merged), total / 1048576.0))
    return merged


def collect(depth=3):
    rd = nrtread.open_reader()
    act = PR.act_client()
    PR.act = act
    print("[opp12] BFS 从敌方 HealthBar 0x%x 出发 depth=%d" % (HP_OPP, depth))
    t0 = time.time()
    seen = bfs(rd, HP_OPP, depth)
    print("[opp12] BFS 完成 %.1fs，可达 %d 个对象" % (time.time() - t0, len(seen)))
    wins = wins_of(seen)

    def snap_all():
        out = {}
        for k, (lo, hi) in enumerate(wins):
            parts = []
            a = lo
            while a < hi:
                n = min(MAXB, hi - a)
                try:
                    parts.append(rd.block_bin(a, n))
                except Exception:
                    parts.append(b"\x00" * n)
                a += n
            out[k] = np.frombuffer(b"".join(parts), dtype="<f4").copy()
        return out

    A = snap_all()
    print("[opp12] S0 落盘 %d 窗口 / %d floats" % (len(A), sum(x.size for x in A.values())))
    if not summon_ok():
        print("[opp12] 召唤失败，退出")
        return 1
    B = snap_all()

    data = {"nwin": np.array([len(wins)], dtype=np.int32)}
    for k, (lo, hi) in enumerate(wins):
        data["lo_%d" % k] = np.array([lo], dtype=np.uint64)
        data["A_%d" % k] = A[k]
        data["B_%d" % k] = B[k]
    np.savez_compressed(NPZ, **data)
    print("[opp12] 落盘 %s" % NPZ)
    return 0


def analyze(limit=40):
    d = np.load(NPZ)
    n = int(d["nwin"][0])
    total = 0
    hits = []
    for k in range(n):
        lo = int(d["lo_%d" % k][0])
        A = d["A_%d" % k].astype(np.float64)
        B = d["B_%d" % k].astype(np.float64)
        m = min(A.size, B.size)
        i = np.arange(0, m - 2)
        pa = np.stack([A[i], A[i + 1], A[i + 2]], 1)
        pb = np.stack([B[i], B[i + 1], B[i + 2]], 1)
        fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1)
        box = ((np.abs(pa) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1)
               & (np.abs(pb) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1))
        jump = np.linalg.norm(pb - pa, axis=1)
        gx = pb[:, 0]
        gv = (pb[:, 1] + pb[:, 2]) / SQ2
        gd = np.sqrt(gx * gx + gv * gv)
        sel = fin & box & (jump > JUMP) & (gd < NEAR)
        cnt = int(sel.sum())
        total += cnt
        print("[opp12] 窗口%d %d floats  命中 %d" % (k, m, cnt))
        for j in np.nonzero(sel)[0]:
            j = int(j)
            hits.append((lo + j * 4, pa[j], pb[j], jump[j], gd[j],
                         (pb[j][1] - pb[j][2]) / SQ2))
    print("[opp12] 合计 %d" % total)
    hits.sort(key=lambda t: -t[4])
    for a, pa, pb, jp, gd, h in hits[:limit]:
        print("  0x%x A=%s B=%s  跳%.2f 地距%.2f 高%+.2f"
              % (a, np.round(pa, 2), np.round(pb, 2), jp, gd, h))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    if a.dump:
        return collect(a.depth)
    if a.analyze:
        return analyze(a.limit)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
