"""敌方坐标：只扫「敌方 HealthBar 所在的那个小段」。

## 为什么换到这个段
`pos_enemy2` 的 dump 用了 `--min-mb 40`，只覆盖 ≥40 MB 的 14 个大段。
但敌方 `HealthBar` 实测落在 **`0x76e5a7de7000-0x76e5a8577000`（7.6 MB）** ——
这个段从来没被扫过。角色本体与它的 UI 组件通常由同一批 C# 对象持有，
敌方的 Transform 极可能就在这个段里。

## 判据（四态，全部与坐标系约定无关）
    S0 : 静置
    S1 : 召唤一次 → 敌人瞬移到我身边
    S2 : 走开 3 s → 敌人留在原地不动（缓存/广播值会跟着我变）
    S3 : 再次召唤 → 敌人又瞬移到我身边

要求：`|p1−self1| < 2.5`、`|p2−p1| < 0.35`、`|p2−self2| > 2.5`、`|p3−self3| < 2.5`、
      且 `|p1−p3| > 1.0`（两次召唤落点不同）。四态里"只在召唤时变"的才是真身。

用法：
    py pos_opp4.py --dump      # 采集并落盘 models/opp_seg_raw.npz
    py pos_opp4.py --analyze   # 只做本地分析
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
NPZ = os.path.join(HERE, "..", "models", "opp_seg_raw.npz")
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

# 敌方 HealthBar 实测所在段（2026-11-05 12:5x，pid 9383）
SEG = (0x76e5a7de7000, 0x76e5a8577000)

NEAR = 2.5
STAY_TOL = 0.35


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
    pad = len(buf) % 4
    if pad:
        buf = buf[:-pad]
    return np.frombuffer(buf, dtype="<f4").copy()


def self_p():
    return np.array(PR.r3(int(json.load(open(CACHE, encoding="utf-8"))["self_cur"], 16)),
                    dtype=np.float32)


def collect(path):
    rd = nrtread.open_reader()
    act = PR.act_client()
    lo, hi = SEG
    print("[opp4] 段 0x%x-0x%x %.1f MB" % (lo, hi, (hi - lo) / 1048576))

    s0 = self_p()
    S0 = snap(rd, lo, hi)
    print("[opp4] S0 self=%s" % (tuple(np.round(s0, 2)),))

    # 先把敌人拉到我身边
    PR.summon()
    s1 = self_p()
    S1 = snap(rd, lo, hi)
    print("[opp4] S1 self=%s" % (tuple(np.round(s1, 2)),))

    # 走开 3 s：真身不动，广播值会跟着我变
    d = 2 if s1[0] < 0 else 6
    PR.move(act, d, 3.0)
    time.sleep(0.4)
    s2 = self_p()
    S2 = snap(rd, lo, hi)
    print("[opp4] S2 self=%s" % (tuple(np.round(s2, 2)),))

    # 再召唤一次：真身又跳回来，且落点与 S1 不同
    PR.summon()
    s3 = self_p()
    S3 = snap(rd, lo, hi)
    print("[opp4] S3 self=%s" % (tuple(np.round(s3, 2)),))

    np.savez_compressed(path, S0=S0, S1=S1, S2=S2, S3=S3,
                        s0=s0, s1=s1, s2=s2, s3=s3,
                        seg=np.array([lo, hi], dtype=np.uint64))
    print("[opp4] 落盘 %s (%.1f MB)" % (path, os.path.getsize(path) / 1048576))


def analyze(path, limit=20):
    z = np.load(path)
    S0, S1, S2, S3 = z["S0"], z["S1"], z["S2"], z["S3"]
    s0, s1, s2, s3 = z["s0"], z["s1"], z["s2"], z["s3"]
    lo = int(z["seg"][0])
    n = min(S0.size, S1.size, S2.size, S3.size) - 2
    with np.errstate(invalid="ignore", over="ignore"):
        p0 = np.stack([S0[0:n], S0[1:n + 1], S0[2:n + 2]], 1)
        p1 = np.stack([S1[0:n], S1[1:n + 1], S1[2:n + 2]], 1)
        p2 = np.stack([S2[0:n], S2[1:n + 1], S2[2:n + 2]], 1)
        p3 = np.stack([S3[0:n], S3[1:n + 1], S3[2:n + 2]], 1)
        fin = np.isfinite(p0).all(1) & np.isfinite(p1).all(1) & np.isfinite(p2).all(1) & np.isfinite(p3).all(1)
        box = (np.abs(p1[:, 0]) < 8.5) & (np.abs(p1[:, 1]) < 6.5) & (np.abs(p1[:, 2]) < 6.5)
        d1 = np.linalg.norm(p1 - s1, axis=1)
        d2 = np.linalg.norm(p2 - p1, axis=1)
        d2s = np.linalg.norm(p2 - s2, axis=1)
        d3 = np.linalg.norm(p3 - s3, axis=1)
        d13 = np.linalg.norm(p3 - p1, axis=1)
        ok = fin & box & (d1 < NEAR) & (d2 < STAY_TOL) & (d2s > 2.5) & (d3 < NEAR) & (d13 > 1.0)
    idx = np.nonzero(ok)[0]
    print("[opp4] 通过四态门 %d 个" % idx.size)
    rows = []
    for i in idx:
        i = int(i)
        rows.append((lo + i * 4, float(d2[i]), float(d13[i]), p1[i].copy(), p2[i].copy(), p3[i].copy()))
    rows.sort(key=lambda r: r[2], reverse=True)
    for addr, stay, jump, a, b, c in rows[:limit]:
        print("  0x%012x 留%5.3f 跳%5.2f  S1=%s S2=%s S3=%s"
              % (addr, stay, jump,
                 tuple(np.round(a, 2)), tuple(np.round(b, 2)), tuple(np.round(c, 2))))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    if a.dump:
        collect(NPZ)
    if a.analyze or not a.dump:
        if not os.path.exists(NPZ):
            print("[opp4] 没有 %s，先跑 --dump" % NPZ)
            return 1
        analyze(NPZ, a.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
