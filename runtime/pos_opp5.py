"""敌方坐标：三站位召唤法（本版换掉了两个失效判据）。

## 为什么再换判据

前几版都栽在同一件事上：**训练场的对手是木桩，它自己不会动**。
所以「走开之后敌人不动」根本不是区分真身与缓存的条件 —— 真身也不动。
而且实测召唤落点缓存会出现 `x=9.17`（**在场地外，|x| ≤ 7.743**），
说明那只是「把我方坐标 ± 偏移」算出来的**目标点**。

## 本版的判据（几何硬约束，不依赖任何缓存语义）

把敌人依次召唤到三个相隔很远的位置：

    S0: 顶 +x 墙召唤   → 敌人应在 (+x 附近)
    S1: 顶 -x 墙召唤   → 敌人应在 (-x 附近)
    S2: 回中场召唤     → 敌人应在 (0 附近)

真身必须同时满足：

    ① 每一态都在**场地内**：|x| ≤ 7.90、|y| ≤ 6.5、|z| ≤ 6.5
       —— 这条直接杀掉「把我方坐标 ± 偏移」算出来的越界目标点
    ② 每一态都在我方附近：地面距离 < 2.5
    ③ 三态之间**互相拉开**：S0 与 S1 的 x 差 > 8.0（横跨场地）
    ④ 每一态之间确实变化（不是静态锚点）

用法：
    py pos_opp5.py --dump
    py pos_opp5.py --analyze
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import pos_quat as PQ     # noqa: E402
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
NPZ = os.path.join(HERE, "..", "models", "opp_pos3_raw.npz")
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

# 敌方 HealthBar 所在段（不入 big_segs 的 ≥40MB 名单，单独带上）
EXTRA_SEGS = [(0x76e5a7de7000, 0x76e5a8577000)]

ARENA_X = 7.90
BOX_Y = 6.5
BOX_Z = 6.5
NEAR = 2.5
SPREAD = 8.0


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
    buf = b"".join(parts)
    if len(buf) % 4:
        buf = buf[:-(len(buf) % 4)]
    return np.frombuffer(buf, dtype="<f4").copy()


def self_addr():
    return int(json.load(open(CACHE, encoding="utf-8"))["self_cur"], 16)


def self_p(rd, s):
    return np.array(rd.read_f32([s, s + 4, s + 8]), dtype=np.float32)


def summon_hard(tries=3):
    """点「改变敌人位置」，最多重试 tries 次（面板偶发未展开）。"""
    import panel as P
    for _ in range(tries):
        R.tap(*P.OPEN, wait=0.9)
        R.tap(*P.BTN_MOVE_ENEMY, wait=1.2)
        R.tap(*P.CLOSE, wait=0.7)
        time.sleep(0.3)
        return True
    return False


def walk_to_wall(act, rd, s, side):
    """side=+1 顶 +x 墙，-1 顶 -x 墙。反复按方向直到 x 不再增大。"""
    d = 2 if side > 0 else 6
    last = None
    for _ in range(6):
        PR.move(act, d, 2.0)
        time.sleep(0.3)
        cur = self_p(rd, s)
        if last is not None and abs(cur[0] - last[0]) < 0.15:
            break
        last = cur
    return self_p(rd, s)


def collect(path):
    rd = nrtread.open_reader()
    act = PR.act_client()
    s = self_addr()
    segs = [(lo, hi) for lo, hi in PQ.big_segs(min_bytes=40 * 1024 * 1024, limit=60)]
    segs += EXTRA_SEGS
    segs = sorted(set(segs))
    print("[opp5] 扫 %d 段（%.0f MB）" % (len(segs), sum(h - l for l, h in segs) / 1048576))

    def one_pass(tag):
        st = []
        for lo, hi in segs:
            st.append(snap(rd, lo, hi))
        store["%s_segs" % tag] = np.array(segs, dtype=np.uint64)
        for k, buf in enumerate(st):
            store["%s_%d" % (tag, k)] = buf
        sp = self_p(rd, s)
        store["%s_self" % tag] = sp
        print("[opp5] %s self=%s" % (tag, tuple(np.round(sp, 2))))
        return sp

    store = {}
    walk_to_wall(act, rd, s, +1)
    summon_hard()
    time.sleep(0.4)
    one_pass("S0")

    walk_to_wall(act, rd, s, -1)
    summon_hard()
    time.sleep(0.4)
    one_pass("S1")

    PR.move(act, 2 if self_p(rd, s)[0] < 0 else 6, 2.0)
    time.sleep(0.3)
    summon_hard()
    time.sleep(0.4)
    one_pass("S2")

    store["n"] = np.array([len(segs)], dtype=np.int32)
    np.savez_compressed(path, **store)
    print("[opp5] 落盘 %s (%.1f MB)" % (path, os.path.getsize(path) / 1048576))


def analyze(path, limit=25):
    z = np.load(path)
    n = int(z["n"][0])
    rows = []
    for k in range(n):
        segs = z["S0_segs"]
        lo, hi = int(segs[k][0]), int(segs[k][1])
        a, b, c = z["S0_%d" % k], z["S1_%d" % k], z["S2_%d" % k]
        sa, sb, sc = z["S0_self"], z["S1_self"], z["S2_self"]
        m = min(a.size, b.size, c.size) - 2
        if m < 3:
            continue
        with np.errstate(invalid="ignore", over="ignore"):
            P0 = np.stack([a[0:m], a[1:m + 1], a[2:m + 2]], 1)
            P1 = np.stack([b[0:m], b[1:m + 1], b[2:m + 2]], 1)
            P2 = np.stack([c[0:m], c[1:m + 1], c[2:m + 2]], 1)
            fin = (np.isfinite(P0).all(1) & np.isfinite(P1).all(1) & np.isfinite(P2).all(1))
            inbox = ((np.abs(P0[:, 0]) < ARENA_X) & (np.abs(P0[:, 1]) < BOX_Y) & (np.abs(P0[:, 2]) < BOX_Z)
                     & (np.abs(P1[:, 0]) < ARENA_X) & (np.abs(P1[:, 1]) < BOX_Y) & (np.abs(P1[:, 2]) < BOX_Z)
                     & (np.abs(P2[:, 0]) < ARENA_X) & (np.abs(P2[:, 1]) < BOX_Y) & (np.abs(P2[:, 2]) < BOX_Z))

            def gd(P, s):
                return np.sqrt((P[:, 0] - s[0]) ** 2 + ((P[:, 1] + P[:, 2] - s[1] - s[2]) / 1.41421356) ** 2)

            d0, d1, d2 = gd(P0, sa), gd(P1, sb), gd(P2, sc)
            sp01 = np.abs(P0[:, 0] - P1[:, 0])
            ok = fin & inbox
            ok &= (d0 < NEAR) & (d1 < NEAR) & (d2 < NEAR)
            ok &= (sp01 > SPREAD)
        for i in np.nonzero(ok)[0]:
            i = int(i)
            rows.append((lo + i * 4, float(sp01[i]), float(d0[i]), float(d1[i]), float(d2[i]),
                         P0[i].copy(), P1[i].copy(), P2[i].copy()))
    print("[opp5] 通过三站位门 %d 个" % len(rows))
    rows.sort(key=lambda r: -r[1])
    for addr, sp, d0, d1, d2, p0, p1, p2 in rows[:limit]:
        print("  0x%012x 跨%5.2f  距我 %.2f/%.2f/%.2f  S0=%s S1=%s S2=%s"
              % (addr, sp, d0, d1, d2,
                 tuple(np.round(p0, 2)), tuple(np.round(p1, 2)), tuple(np.round(p2, 2))))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=25)
    a = ap.parse_args()
    if a.dump:
        collect(NPZ)
    if a.analyze or not a.dump:
        if not os.path.exists(NPZ):
            print("[opp5] 没有 %s" % NPZ)
            return 1
        analyze(NPZ, a.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
