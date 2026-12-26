#!/usr/bin/env python3
"""pos_opp13.py — 敌方实时坐标：击退差分 + 归位快照（A/B/C 三拍）

十二版的教训汇总：
  · 「召唤」会重写大量落点缓存（数据侧 x=self.x、z 固定），真身和缓存一起动 → 天生分不开
  · 「站墙边」会把敌人推出场地（x=8.72 > 7.743），两态都撞墙 → 位移 0
  · 只用「跳变 + 贴身」不做绝对位置约束，会被 100 万条基向量/矩阵元素占满

本版协议（**不打召唤，只打敌人本体**）：
  1. 短按复位（敌人回出生点、血量回满，血量验证）
  2. 走到参考点 R（离出生点 skill1 射程内），等 0.6 s
  3. 快照 A            ← self 精确停在 R
  4. 打 skill1（血量验证命中）→ 敌人被击退
  5. 走回 R（误差 < 0.06），等 1.5 s（等特效散场）
  6. 快照 B            ← self 又精确停在 R
  7. 再打一次、再回 R → 快照 C

判据（离线做）：
  ①  两段位移都 > MOVE_MIN(0.15)
  ②  两段位移方向一致（余弦 > 0.5）
  ③  A/B/C 全在场地盒内 |x|≤7.9 / |y|,|z|≤4.5
  ④  |B−R| > |A−R| 且 |C−R| > |B−R|（被持续推开）
  因为每次快照 self 都在 R，所有 self 广播缓存在三态里完全相同 → 差分后自动归零。

用法：py pos_opp13.py --dump / --analyze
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
                   "models", "opp_kb13.npz")

MAXB = 256 * 1024
SQ2 = 1.41421356
ARENA_X = 7.9
BOX_Y = 4.5
BOX_Z = 4.5
MOVE_MIN = 0.15
COS_MIN = 0.5
POS_TOL = 0.06

SEGS = [
    (0x76e670000000, 0x76e67c000000),   # 我方所在 192 MB 段（主要目标）
    (0x76e5a0107000, 0x76e5ae03b000),   # 140 MB
    (0x76e5a7de7000, 0x76e5a8577000),   # 敌方 HealthBar 小段
]


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return np.array([float(x) for x in v], dtype=np.float64)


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


def reset_ok(tries=3):
    for i in range(tries):
        _, ho0, _ = hp_pair()
        R.tap(1024, 88, wait=1.7)
        time.sleep(0.8)
        _, ho1, _ = hp_pair()
        if ho1 > 0.995:
            print("[opp13] 复位 try%d  hp_opp %.4f -> %.4f  OK" % (i + 1, ho0, ho1))
            return True
        print("[opp13] 复位 try%d  hp_opp %.4f -> %.4f" % (i + 1, ho0, ho1))
    return False


def hit_ok(times=1):
    _, ho0, _ = hp_pair()
    for _ in range(times):
        PR.act.send("act1 10")
        time.sleep(1.05)
    _, ho1, _ = hp_pair()
    ok = ho1 < ho0 - 0.002
    print("[opp13] 攻击  hp_opp %.4f -> %.4f  %s" % (ho0, ho1, "OK" if ok else "MISS"))
    return ok


def goto(rd, act, target, tol=0.55):
    """按 x 轴把自己挪到 target，多余行程用短按。"""
    for _ in range(12):
        p = r3(rd, SELF_A)
        dx = target[0] - p[0]
        if abs(dx) < tol:
            return p
        d = 2 if dx > 0 else 6
        sec = min(1.6, max(0.3, abs(dx) / 3.4))
        PR.move(act, d, sec)
        time.sleep(0.25)
    return r3(rd, SELF_A)


def settle_at(rd, act, ref):
    """把 self 精确挪回 ref（x 方向），最多 20 次微调。"""
    for _ in range(20):
        p = r3(rd, SELF_A)
        dx = ref[0] - p[0]
        if abs(dx) < POS_TOL:
            return p
        d = 2 if dx > 0 else 6
        sec = min(0.6, max(0.12, abs(dx) / 3.4))
        PR.move(act, d, sec)
        time.sleep(0.18)
    return r3(rd, SELF_A)


def collect():
    rd = nrtread.open_reader()
    act = PR.act_client()
    PR.act = act

    if not reset_ok():
        print("[opp13] 复位失败，退出")
        return 1
    # 出生点 (4,-2,2.8)；站到 x≈2.4，距离 1.6 < skill1 射程 1.8
    p = goto(rd, act, np.array([2.4, 0, 0]))
    print("[opp13] 走到参考点附近 self=%s" % np.round(p, 3))
    ref = r3(rd, SELF_A)
    ref = settle_at(rd, act, ref)
    print("[opp13] 参考点 R=%s" % np.round(ref, 3))
    time.sleep(0.6)

    data = {"R": np.array(ref, dtype=np.float32), "nseg": np.array([len(SEGS)], dtype=np.int32)}
    for k, (lo, hi) in enumerate(SEGS):
        data["lo_%d" % k] = np.array([lo], dtype=np.uint64)
    for tag in ("A", "B", "C"):
        if tag != "A":
            if not hit_ok(1):
                print("[opp13] %s 拍攻击落空（继续）" % tag)
            p2 = settle_at(rd, act, ref)
            print("[opp13] %s 拍归位 self=%s" % (tag, np.round(p2, 3)))
            time.sleep(1.5)
        selfs = r3(rd, SELF_A)
        data["self_%s" % tag] = np.array(selfs, dtype=np.float32)
        for k, (lo, hi) in enumerate(SEGS):
            data["%s_%d" % (tag, k)] = snap(rd, lo, hi)
        print("[opp13] %s 拍落盘（self=%s）" % (tag, np.round(selfs, 3)))

    np.savez_compressed(NPZ, **data)
    print("[opp13] 落盘 %s" % NPZ)
    return 0


def analyze(limit=40, near=6.0):
    d = np.load(NPZ)
    nseg = int(d["nseg"][0])
    ref = d["R"].astype(np.float64)
    print("[opp13] R=%s  self A/B/C=%s / %s / %s" % (
        np.round(ref, 2), np.round(d["self_A"], 2), np.round(d["self_B"], 2),
        np.round(d["self_C"], 2)))
    total = 0
    hits = []
    for k in range(nseg):
        lo = int(d["lo_%d" % k][0])
        P_ = {t: d["%s_%d" % (t, k)].astype(np.float64) for t in ("A", "B", "C")}
        m = min(a.size for a in P_.values())
        i = np.arange(0, m - 2)
        p = {t: np.stack([a[i], a[i + 1], a[i + 2]], 1) for t, a in P_.items()}
        fin = np.ones(m - 2, dtype=bool)
        for t in p:
            fin &= np.isfinite(p[t]).all(1)
        box = np.ones(m - 2, dtype=bool)
        for t in p:
            box &= (np.abs(p[t]) < np.array([ARENA_X, BOX_Y, BOX_Z])).all(1)
        v1 = p["B"] - p["A"]
        v2 = p["C"] - p["B"]
        d1 = np.linalg.norm(v1, axis=1)
        d2 = np.linalg.norm(v2, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            cos = (v1 * v2).sum(1) / np.maximum(d1 * d2, 1e-9)
        rA = np.linalg.norm(p["A"] - ref, axis=1)
        rB = np.linalg.norm(p["B"] - ref, axis=1)
        rC = np.linalg.norm(p["C"] - ref, axis=1)
        sel = (fin & box
               & (d1 > MOVE_MIN) & (d2 > MOVE_MIN) & (cos > COS_MIN)
               & (rB > rA) & (rC > rB) & (rA < near))
        cnt = int(sel.sum())
        total += cnt
        print("[opp13] 段%d %d floats  击退门命中 %d" % (k, m, cnt))
        for j in np.nonzero(sel)[0]:
            j = int(j)
            hits.append((lo + j * 4, p["A"][j], p["B"][j], p["C"][j],
                         d1[j], d2[j], cos[j], rA[j], rB[j], rC[j]))
    print("[opp13] 合计 %d" % total)
    hits.sort(key=lambda t: t[7])
    for a, pa, pb, pc, d1, d2, cs, rA, rB, rC in hits[:limit]:
        print("  0x%x A=%s B=%s C=%s | 步 %.2f/%.2f 同向 %.2f 距R %.2f→%.2f→%.2f"
              % (a, np.round(pa, 2), np.round(pb, 2), np.round(pc, 2),
                 d1, d2, cs, rA, rB, rC))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--near", type=float, default=6.0)
    a = ap.parse_args()
    if a.dump:
        return collect()
    if a.analyze:
        return analyze(a.limit, a.near)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
