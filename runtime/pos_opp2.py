"""找敌方实时坐标 —— 召唤差分 + 距我方距离双判据。

为什么不用 pos_rebuild.scan_shell：
    它用 `|y-z| < 0.35` 当「站在地面」的判据。这条判据是**我方坐标系**的
    （我方站立时 y == z，高度 = (y-z)/√2 == 0）。但敌人出生点读出来是
    (4.0, -2.0, 2.8)，|y-z| = 4.8 —— 敌人用的是**另一套表示**（y 是地面高度、
    z 是纵深），这条过滤会把它系统性排除。实测 1826 MB 扫出 658 个「薄壳」
    全是 self 侧的广播值，裁决表里没有一个是真敌人（保存后召唤它一动不动）。

本脚本的判据完全不依赖 y/z 约定，只看两条因果：
    ① 召唤后值必须改变，且新位置离我方的**朴素三维距离**很小（游戏把敌人丢到身边）
    ② 我方挪动后再召唤，它必须**再变一次**，且仍然离我方很近
三条快照（S0 复位后 / S1 第一次召唤后 / S2 移位再召唤后）全进程差分。

用法：
    py pos_opp2.py            # 全流程，写 models/pos_field.json 的 opp_cur
    py pos_opp2.py --self 0x..  # 指定我方地址（默认从 pos_field.json 读 self_cur）
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import pos_quat as PQ     # noqa: E402
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
NEAR = 2.0          # 「敌人被丢到身边」的朴素距离上限（身位）
MIN_MOVE = 0.05     # 一次召唤让它至少移动这么多
MAX_MOVE = 4.0


def snap_segs(rd, segs):
    """把若干段读成 {段: ndarray}。"""
    out = {}
    for lo, hi in segs:
        parts = []
        a = lo
        while a < hi:
            n = min(MAXB, hi - a)
            try:
                parts.append(rd.block_bin(a, n))
            except Exception:
                parts.append(b"\x00" * n)
            a += n
        out[(lo, hi)] = np.frombuffer(b"".join(parts), dtype="<f4").copy()
    return out


def diff_triples(A, B, lo, thr=MIN_MOVE):
    """逐 float 差分，返回「整三元组里至少一个分量变了 thr 以上」的起点下标。"""
    n = min(A.size, B.size)
    a, b = A[:n], B[:n]
    with np.errstate(invalid="ignore"):
        d = np.abs(b - a)
        d = np.where(np.isfinite(d), d, 0.0)
        moved = d > thr
        if n < 4:
            return np.zeros(0, dtype=int), None
        # 三元组内任一分量变动
        any3 = moved[:-2] | moved[1:-1] | moved[2:]
    return np.nonzero(any3)[0], moved


def plain_dist(p, s):
    return float(np.sqrt(sum((float(p[i]) - float(s[i])) ** 2 for i in range(3))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", dest="self_a", default="")
    ap.add_argument("--min-mb", type=int, default=8)
    a = ap.parse_args()

    cache = os.path.join(HERE, "..", "models", "pos_field.json")
    self_a = int(a.self_a, 16) if a.self_a else 0
    if not self_a:
        d = json.load(open(cache, encoding="utf-8"))
        self_a = int(d["self_cur"], 16)
    print("[opp2] pid=%s self=0x%x" % (R.pid(), self_a))

    rd = nrtread.open_reader()
    act = PR.act_client()
    import panel as P

    segs = [s for s in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60)
            if s[0] >= 0x1000000000]
    print("[opp2] 段 %d / %.0f MB" % (len(segs), sum(h - l for l, h in segs) / 1048576))

    # ---- 把我方挪到中场（撞墙法结束时会贴在 -x 墙，贴墙时召唤落点退化）
    PR.move(act, 2, 2.5)
    PR.press_reset()
    S0 = snap_segs(rd, segs)
    s0 = PR.r3(self_a)

    print("[opp2] 第一次召唤 …")
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.8)
    S1 = snap_segs(rd, segs)
    s1 = PR.r3(self_a)
    print("       我方 %s → %s" % (tuple(round(v, 3) for v in s0),
                                   tuple(round(v, 3) for v in s1)))

    # 第一次召唤：找「变了」且「新值离我方很近」
    cand = {}
    for (lo, hi) in segs:
        idx, _ = diff_triples(S0[(lo, hi)], S1[(lo, hi)], lo)
        if idx.size == 0:
            continue
        A, B = S0[(lo, hi)], S1[(lo, hi)]
        for i in idx:
            i = int(i)
            p0 = A[i:i + 3]
            p1 = B[i:i + 3]
            if not np.all(np.isfinite(p0)) or not np.all(np.isfinite(p1)):
                continue
            if plain_dist(p1, s1) > NEAR:
                continue
            key = tuple(round(float(v), 3) for v in p1)
            cand.setdefault(key, lo + i * 4)
    print("[opp2] 第一次召唤命中「变了且贴着我方」的值组：%d" % len(cand))
    if not cand:
        print("[opp2] 无候选，中止")
        return 1

    # ---- 挪开我方，再召唤一次
    PR.move(act, 2, 1.5)
    PR.move(act, 4, 1.2)
    s2 = PR.r3(self_a)
    print("[opp2] 第二次召唤（我方已挪到 %s）…" % (tuple(round(v, 3) for v in s2),))
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.8)
    S2 = snap_segs(rd, segs)
    s3 = PR.r3(self_a)

    rows = []
    for key, addr in cand.items():
        q1 = PR.r3(addr)
        q2 = PR.r3(addr)
        moved = plain_dist(q2, q1)
        near = plain_dist(q2, s3)
        rows.append((addr, key, moved, near))
    rows.sort(key=lambda r: r[3])

    print("\n  %-16s %-28s %8s %8s  %s"
          % ("addr", "第一次召唤后", "再变", "距我方", "裁决"))
    best = 0
    for addr, key, moved, near in rows:
        ok = (moved > MIN_MOVE) and (moved < MAX_MOVE) and (near < NEAR)
        print("  0x%012x %-28s %8.3f %8.3f  %s"
              % (addr, str(tuple(round(v, 2) for v in key)), moved, near,
                 "★敌人" if ok else "-"))
        if ok and not best:
            best = addr
    if not best:
        print("[opp2] 没有候选通过两次召唤")
        return 1

    print("[opp2] 选定敌方 0x%x = %s" % (best, tuple(round(v, 3) for v in PR.r3(best))))

    d = json.load(open(cache, encoding="utf-8"))
    d.update({"pid": int(R.pid()), "opp_cur": "0x%x" % best,
              "opp_pos": [round(float(v), 4) for v in PR.r3(best)]})
    json.dump(d, open(cache, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[opp2] 已写入 %s" % cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
