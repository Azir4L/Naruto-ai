# -*- coding: utf-8 -*-
"""pos_opp14 —— 让敌人自己动（面板「敌人攻击」开关），我方原地不动。

此前 13 版的共同缺陷：所有「动态证据」都来自**我方移动**或**召唤瞬移**，
于是 self-广播缓存（把 self 坐标抄进对象池的那批）与真身同时变化，无法区分。

本版换一个物理过程：打开面板的「敌人攻击」开关后，木桩会朝我走过来并出招。
- 我方**完全不移动**（不按方向键），self 两拍逐字节相同
- 敌人**必须移动**（走过来）→ 真身的地址必然变化
- 任何 self-广播缓存：self 没变 → 它们也不变 → 差分归零

判据（四门，全部要过）：
  A. 两拍都有限且落在场地盒内  |x|<=BOX_X(9.0)  |y|,|z|<=BOX_Y(6.5)
  B. 位移 |pB-pA| > MOVE_MIN(0.6)              —— 真的动了
  C. 地面距离变小  gd(B,self) < gd(A,self) - APPROACH(0.5)  —— 朝我走过来
  D. self 两拍差 < SELF_TOL(0.05)              —— 我方确实没动（否则本拍作废）

用法：
  py pos_opp14.py --dump       # 采集，落盘 models/opp_walk.npz
  py pos_opp14.py --analyze    # 只做离线筛选
"""
import argparse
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
BOX_Y = 6.5
MOVE_MIN = 0.6
APPROACH = 0.5
SELF_TOL = 0.05
NPZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "opp_walk.npz")

# 面板第一行开关坐标（2560x1440）
T_ENEMY_ATTACK = (389, 290)
T_FORBID_HEAL = (1167, 290)


def r3(rd, a):
    return np.array(rd.read_f32([a, a + 4, a + 8]), dtype=np.float32)


def ground(p, s):
    return float(((p[0] - s[0]) ** 2 + (((p[1] - s[1]) + (p[2] - s[2])) / SQ2) ** 2) ** 0.5)


def self_addr():
    import json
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
    """大段 + 敌方 HealthBar 小段。"""
    out = []
    for lo, hi in PQ.big_segs(min_bytes=32 * 1024 * 1024, limit=60):
        out.append((int(lo), int(hi)))
    extra = [(0x76e5a7de7000, 0x76e5a8577000)]
    for e in extra:
        if e not in out:
            out.append(e)
    return out


def read_seg(rd, lo, hi):
    n = (hi - lo) // 4
    buf = np.zeros(n, dtype=np.float32)
    a = lo
    i = 0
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


def snap(rd, sg):
    return [read_seg(rd, lo, hi) for lo, hi in sg]


def toggle(pos, name, want=True):
    """用 panel.set_switch 幂等设置开关（它自己会开/关面板）。"""
    changed = P.set_switch(pos, want)
    print("[opp14] 开关 %s -> %s%s" % (name, "开" if want else "关",
                                       "（已切换）" if changed else "（本来就对）"))


def collect():
    rd = nrtread.open_reader()
    act = PR.act_client()
    s = self_addr()
    sg = segs()
    tot = sum(hi - lo for lo, hi in sg) / 1024.0 / 1024.0
    print("[opp14] self=0x%x 段 %d 个 / %.0f MB  pid=%s" % (s, len(sg), tot, rd.pid()))

    R.tap(1024, 88, wait=1.8)          # 短按复位：敌人回出生点、满血
    time.sleep(1.0)
    # 保证「禁止回复」是开着的（木桩不回血），再打开「敌人攻击」
    toggle(P.SW_NO_REGEN, "禁止回复", True)
    toggle(P.SW_ENEMY_ATK, "敌人攻击", True)

    s0 = r3(rd, s)
    print("[opp14] A 拍 self=%s" % np.round(s0, 3))
    A = snap(rd, sg)
    t0 = time.time()

    # 全程不按任何键；等木桩走过来（最多 4 s）
    time.sleep(3.5)

    s1 = r3(rd, s)
    print("[opp14] B 拍 self=%s  (A->B self 差 %.3f)" %
          (np.round(s1, 3), float(np.linalg.norm(s1 - s0))))
    B = snap(rd, sg)
    print("[opp14] 采集完成 %.1fs  落盘 %s" % (time.time() - t0, os.path.basename(NPZ)))

    d = {"nseg": np.array([len(sg)]), "selfA": s0, "selfB": s1}
    for k, (lo, hi) in enumerate(sg):
        d["lo_%d" % k] = np.array([lo])
        d["A_%d" % k] = A[k]
        d["B_%d" % k] = B[k]
    os.makedirs(os.path.dirname(NPZ), exist_ok=True)
    np.savez(NPZ, **d)
    return NPZ


def analyze(limit=30):
    d = np.load(NPZ)
    n = int(d["nseg"][0])
    sA = d["selfA"].astype(np.float64)
    sB = d["selfB"].astype(np.float64)
    ds = float(np.linalg.norm(sB - sA))
    print("[opp14] self A=%s B=%s  |Δself|=%.4f（门限 %.3f）" %
          (np.round(sA, 3), np.round(sB, 3), ds, SELF_TOL))
    if ds > SELF_TOL:
        print("!! 我方在两拍之间动了，本拍数据不可用")
    tot = 0
    rows = []
    for k in range(n):
        lo = int(d["lo_%d" % k][0])
        A = d["A_%d" % k].astype(np.float64)
        B = d["B_%d" % k].astype(np.float64)
        m = min(A.size, B.size)
        i = np.arange(0, m - 2)
        pa = np.stack([A[i], A[i + 1], A[i + 2]], 1)
        pb = np.stack([B[i], B[i + 1], B[i + 2]], 1)
        fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1)
        inbox = (np.abs(pa[:, 0]) <= BOX_X) & (np.abs(pb[:, 0]) <= BOX_X) & \
                (np.abs(pa[:, 1]) <= BOX_Y) & (np.abs(pb[:, 1]) <= BOX_Y) & \
                (np.abs(pa[:, 2]) <= BOX_Y) & (np.abs(pb[:, 2]) <= BOX_Y)
        mv = np.linalg.norm(pb - pa, axis=1)
        ga = np.sqrt((pa[:, 0] - sA[0]) ** 2 + (((pa[:, 1] - sA[1]) + (pa[:, 2] - sA[2])) / SQ2) ** 2)
        gb = np.sqrt((pb[:, 0] - sB[0]) ** 2 + (((pb[:, 1] - sB[1]) + (pb[:, 2] - sB[2])) / SQ2) ** 2)
        sel = fin & inbox & (mv > MOVE_MIN) & (gb < ga - APPROACH)
        idx = np.nonzero(sel)[0]
        print("  段%d 门内 %d" % (k, idx.size))
        for j in idx:
            j = int(j)
            rows.append((lo + j * 4, pa[j], pb[j], mv[j], ga[j], gb[j]))
            tot += 1
    print("\n[opp14] 合计通过 %d 个候选" % tot)
    rows.sort(key=lambda r: r[5])          # 按 B 拍距我最近排序
    for a, pa, pb, mv, ga, gb in rows[:limit]:
        hA = (pa[1] - pa[2]) / SQ2
        hB = (pb[1] - pb[2]) / SQ2
        print("  0x%x A=%s B=%s 步%.2f 距我 %.2f->%.2f hA=%+.2f hB=%+.2f"
              % (a, np.round(pa, 3), np.round(pb, 3), mv, ga, gb, hA, hB))
    return tot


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
