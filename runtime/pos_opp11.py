#!/usr/bin/env python3
"""pos_opp11.py — 敌方实时坐标：中央站位 + 逐次击退递进

opp10 的教训：站在 +x 墙边召唤，敌人被击退会撞墙/超出场地（B 端 x=8.72 > 7.743），
且 S2 与 S3 完全一致（两只都是撞墙后的同一个值）→ 分不出真身与落点缓存。

本版：
  S0  走到场地中央（|x| < 1.0）静置基线
  S1  召唤（血量验证）
  S2  打 1 下 skill1
  S3  再打 1 下
  S4  再打 1 下

真身判据（全部满足，且**不依赖任何坐标系先验**）：
  ① 三态位移 |S2−S1| / |S3−S2| / |S4−S3| 全部 > STEP_MIN(0.10)  —— 缓存只在召唤时写一次
  ② 三个位移方向一致（相邻位移点积 > 0.30）                        —— 被持续往同一方向推
  ③ 四态全部在场地盒内 |x|≤ARENA_X(8.2) / |y|,|z|≤7.5              —— 排除越界目标点
  ④ 候选与四态我方位置的距离全部 > 0.5                              —— 排除 self 广播
  ⑤ 四态不能有任何两态完全相同

用法：py pos_opp11.py --dump / --analyze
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

SELF_A = 0x76e676ee9b90
NPZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "opp_kb11.npz")

MAXB = 256 * 1024
SQ2 = 1.41421356
ARENA_X = 8.2
BOX_Y = 7.5
BOX_Z = 7.5
STEP_MIN = 0.10
DOT_MIN = 0.30
SELF_MIN = 0.5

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
            print("[opp11] 召唤 try%d  hp_opp %.4f -> %.4f  OK" % (i + 1, ho0, ho1))
            return True
        print("[opp11] 召唤 try%d  %.4f -> %.4f 未命中，重试" % (i + 1, ho0, ho1))
    return False


def hit_once():
    _, ho0, _ = hp_pair()
    PR.act.send("act1 10")
    time.sleep(1.10)
    _, ho1, _ = hp_pair()
    ok = ho1 < ho0 - 0.002
    print("[opp11] 单击  hp_opp %.4f -> %.4f  %s" % (ho0, ho1, "OK" if ok else "MISS"))
    return ok


def goto_center(act, rd):
    """朝 x→0 走：先看当前 x 决定方向，反复微调直到 |x|<1.0。"""
    for _ in range(10):
        p = r3(rd, SELF_A)
        if abs(p[0]) < 1.0:
            return p
        d = 6 if p[0] > 0 else 2          # x>0 → 按 A(-x)；x<0 → 按 D(+x)
        PR.move(act, d, min(1.5, max(0.35, abs(p[0]) / 2.6)))
        time.sleep(0.25)
    return r3(rd, SELF_A)


def collect():
    rd = nrtread.open_reader()
    act = PR.act_client()
    PR.act = act
    sp = goto_center(act, rd)
    print("[opp11] 中央站位 self=%s" % (np.round(sp, 3),))

    data = {}
    selfs = {"S0": r3(rd, SELF_A)}
    for k, (lo, hi) in enumerate(SEGS):
        data["S0_%d" % k] = snap(rd, lo, hi)
    print("[opp11] S0 落盘 %s" % [(k, data["S0_%d" % k].size) for k in range(len(SEGS))])

    if not summon_ok():
        print("[opp11] 召唤失败，退出")
        return 1
    selfs["S1"] = r3(rd, SELF_A)
    for k, (lo, hi) in enumerate(SEGS):
        data["S1_%d" % k] = snap(rd, lo, hi)
    print("[opp11] S1 self=%s" % (np.round(selfs["S1"], 3),))

    for tag in ("S2", "S3", "S4"):
        hit_once()
        selfs[tag] = r3(rd, SELF_A)
        for k, (lo, hi) in enumerate(SEGS):
            data["%s_%d" % (tag, k)] = snap(rd, lo, hi)
        print("[opp11] %s self=%s" % (tag, np.round(selfs[tag], 3)))

    for k, (lo, hi) in enumerate(SEGS):
        data["lo_%d" % k] = np.array([lo], dtype=np.uint64)
    for tag, p in selfs.items():
        data["self_%s" % tag] = np.array(p, dtype=np.float32)
    data["nseg"] = np.array([len(SEGS)], dtype=np.int32)
    np.savez_compressed(NPZ, **data)
    print("[opp11] 落盘 %s" % NPZ)
    return 0


def analyze(limit=40):
    d = np.load(NPZ)
    nseg = int(d["nseg"][0])
    selfs = {t: d["self_%s" % t].astype(np.float64) for t in ("S0", "S1", "S2", "S3", "S4")}
    print("[opp11] self " + "  ".join("%s=%s" % (t, np.round(p, 2)) for t, p in selfs.items()))
    total = 0
    hits = []
    for k in range(nseg):
        lo = int(d["lo_%d" % k][0])
        arr = {t: d["%s_%d" % (t, k)] for t in ("S1", "S2", "S3", "S4")}
        n = min(a.size for a in arr.values())
        i = np.arange(0, n - 2)
        p = {t: np.stack([a[i], a[i + 1], a[i + 2]], 1).astype(np.float64)
             for t, a in arr.items()}
        fin = np.ones(n - 2, dtype=bool)
        for t in ("S1", "S2", "S3", "S4"):
            fin &= np.isfinite(p[t]).all(1)
        box = np.ones(n - 2, dtype=bool)
        for t in ("S1", "S2", "S3", "S4"):
            box &= (np.abs(p[t]) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1)

        v1 = p["S2"] - p["S1"]
        v2 = p["S3"] - p["S2"]
        v3 = p["S4"] - p["S3"]
        d1 = np.linalg.norm(v1, axis=1)
        d2 = np.linalg.norm(v2, axis=1)
        d3 = np.linalg.norm(v3, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            c12 = (v1 * v2).sum(1) / np.maximum(d1 * d2, 1e-9)
            c23 = (v2 * v3).sum(1) / np.maximum(d2 * d3, 1e-9)
        near_self = np.ones(n - 2, dtype=bool)
        for t in ("S1", "S2", "S3", "S4"):
            near_self &= np.linalg.norm(p[t] - selfs[t], axis=1) > SELF_MIN

        m = (fin & box
             & (d1 > STEP_MIN) & (d2 > STEP_MIN) & (d3 > STEP_MIN)
             & (c12 > DOT_MIN) & (c23 > DOT_MIN)
             & near_self)
        cnt = int(m.sum())
        total += cnt
        print("[opp11] 段%d %d floats  递进门命中 %d" % (k, n, cnt))
        for j in np.nonzero(m)[0]:
            j = int(j)
            hits.append((lo + j * 4, p["S1"][j], p["S2"][j], p["S3"][j], p["S4"][j],
                         d1[j], d2[j], d3[j], c12[j], c23[j]))
    print("[opp11] 合计 %d" % total)
    hits.sort(key=lambda t: t[6] + t[7])
    for a, a1, a2, a3, a4, d1, d2, d3, c12, c23 in hits[:limit]:
        print("  0x%x S1=%s S2=%s S3=%s S4=%s | 步长 %.2f/%.2f/%.2f 同向 %.2f/%.2f"
              % (a, np.round(a1, 2), np.round(a2, 2), np.round(a3, 2), np.round(a4, 2),
                 d1, d2, d3, c12, c23))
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
