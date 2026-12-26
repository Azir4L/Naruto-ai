"""敌方坐标第九版：**诊断版** —— 不做筛选，只把「复位后停在出生点」的候选连同召唤后的值一起打出来。

## 为什么要退回来做诊断

第八版加了「A ≈ 出生点 (4,-2,2.8)」这道门，段 0 有 **377 个**候选通过，
但叠加「B 贴身 / B 在场地内 / 跳变 > 2.0」之后变成 **0 个**。
这说明问题不在门太松或太严，而是我对 B 端的样子猜错了 ——
一直在按「B 应该贴在我身边 2.6 以内」去卡，可能敌人的落点比我以为的远，
或者 B 端根本不是同一套坐标。

所以这一版**不设最终判据**，只做两件事：
1. 复位（血量回满验证）→ A 快照
2. 召唤（skill1 打中验证）→ B 快照
3. 把「A 在出生点附近」的全部候选打出来，附 B 值与「B 到我方的地面距离」

看清楚了再写判据，别再盲猜。

用法：
    py pos_opp9.py
    py pos_opp9.py --region 48      # 扫 self ±48 MB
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
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
OUT = os.path.join(HERE, "..", "models", "opp_diag9.npz")

SPAWN = np.array([4.0, -2.0, 2.8], dtype=np.float32)
SPAWN_TOL = 1.2
SQ2 = 1.41421356


def self_p(rd, s):
    return np.array(rd.read_f32([s, s + 4, s + 8]), dtype=np.float32)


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


def hp_pair():
    import htable
    _, o, _ = htable.read_pair()
    return float(o)


def reset_ok(tries=3):
    for k in range(tries):
        h0 = hp_pair()
        R.tap(1024, 88, wait=1.8)
        time.sleep(1.3)
        h1 = hp_pair()
        print("[diag9] 复位 try%d  hp_opp %.4f -> %.4f %s" % (k + 1, h0, h1, "OK" if h1 > 0.995 else "retry"))
        if h1 > 0.995:
            return True
    return False


def summon_ok(act, tries=4):
    import panel as P
    for k in range(tries):
        R.tap(*P.OPEN, wait=0.9)
        R.tap(*P.BTN_MOVE_ENEMY, wait=1.3)
        R.tap(*P.CLOSE, wait=0.8)
        time.sleep(0.4)
        h0 = hp_pair()
        act.send("act1 10")
        time.sleep(1.15)
        h1 = hp_pair()
        hit = h1 < h0 - 0.002
        print("[diag9] 召唤 try%d  hp_opp %.4f -> %.4f %s" % (k + 1, h0, h1, "OK" if hit else "miss"))
        if hit:
            return True
    return False


def walk_to_wall(act, rd, s, side):
    d = 2 if side > 0 else 6
    last = None
    for _ in range(8):
        PR.move(act, d, 2.0)
        time.sleep(0.3)
        cur = self_p(rd, s)
        if last is not None and abs(cur[0] - last[0]) < 0.15:
            break
        last = cur
    return self_p(rd, s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", type=float, default=32.0, help="self 前后多少 MB")
    ap.add_argument("--tol", type=float, default=SPAWN_TOL)
    ap.add_argument("--limit", type=int, default=60)
    a = ap.parse_args()

    cache = json.load(open(CACHE, encoding="utf-8"))
    s = int(cache["self_cur"], 16)
    rd = nrtread.open_reader()
    act = PR.act_client()

    lo = max((s & ~0xFFFFF) - int(a.region * 1024 * 1024), 0x1000)
    hi = (s & ~0xFFFFF) + int(a.region * 1024 * 1024)
    print("[diag9] self=0x%x  窗口 0x%x-0x%x (%.0f MB)" % (s, lo, hi, (hi - lo) / 1048576))

    sp = walk_to_wall(act, rd, s, +1)
    print("[diag9] 到 +x 墙 self=%s（此后不走路）" % (tuple(np.round(sp, 2)),))

    if not reset_ok():
        print("[diag9] 复位失败，退出")
        return 1
    A = snap(rd, lo, hi)
    print("[diag9] A 快照 %d floats" % A.size)

    if not summon_ok(act):
        print("[diag9] 召唤失败，退出")
        return 2
    time.sleep(0.5)
    sp2 = self_p(rd, s)
    B = snap(rd, lo, hi)
    print("[diag9] B 快照 self=%s" % (tuple(np.round(sp2, 2)),))

    n = min(A.size, B.size)
    i = np.arange(1, n - 3)
    with np.errstate(invalid="ignore", over="ignore"):
        pa = np.stack([A[i], A[i + 1], A[i + 2]], 1)
        pb = np.stack([B[i], B[i + 1], B[i + 2]], 1)
        fin = np.isfinite(pa).all(1) & np.isfinite(pb).all(1)
        near_spawn = fin & (np.abs(pa - SPAWN).max(1) < a.tol)
        moved = fin & (np.abs(pa - pb).max(1) > 0.5)
        struct = fin & (A[i - 1] == 0.0) & (A[i + 3] == 0.0)
    vis = near_spawn & (moved | ~moved)  # 只要 A 在出生点附近
    idx = np.nonzero(vis)[0]
    print("[diag9] A≈出生点 %d 个；其中召唤后还动了 %d 个；结构签名 %d 个"
          % (idx.size, int((vis & moved).sum()), int((vis & struct).sum())))

    d_from_self = np.sqrt((pb[idx, 0] - sp2[0]) ** 2 +
                          ((pb[idx, 1] + pb[idx, 2] - sp2[1] - sp2[2]) / SQ2) ** 2)
    jump = np.sqrt(((pa[idx] - pb[idx]) ** 2).sum(1))
    h = (pb[idx, 1] - pb[idx, 2]) / SQ2
    order = np.argsort(d_from_self)
    print("[diag9] 按「召唤后离我多远」升序：")
    for o in order[:a.limit]:
        k = idx[o]
        print("  0x%012x  A=%s  B=%s  距我 %5.2f 跳 %5.2f 高 %+5.2f  结构%s"
              % (lo + int(i[k]) * 4, tuple(np.round(pa[k], 2)), tuple(np.round(pb[k], 2)),
                 d_from_self[o], jump[o], h[o], "Y" if struct[k] else "n"))

    np.savez_compressed(OUT,
                        addr=(lo + i[idx].astype(np.uint64) * 4).astype(np.uint64),
                        A=pa[idx].astype(np.float32), B=pb[idx].astype(np.float32),
                        self_=sp2, lo=np.array([lo], dtype=np.uint64))
    print("[diag9] 候选落盘 %s (%d 个)" % (OUT, idx.size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
