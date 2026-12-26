"""pos_vec.py —— 用「传送落点差」测出我方**真实位移矢量**，再按矢量精确定位我方坐标

为什么这是目前唯一有硬判据的方法
--------------------------------
之前所有找「我方」的路线只判断「按键后动没动」（布尔）。特效、计时器、相机、
四元数基向量都能满足它：本轮实测 4700 万候选里 330 个「四向全对」，全是
(0,0,±1)/(±1,0,0) 这类单位基向量，任何布尔判据都拦不住。

面板「改变敌人位置」把对手瞬移到我方身边，且**落点由我方位置决定**。于是：

    P0 = 传送落点(自我在 S0)
    走一段 → S1 = S0 + Δ
    P1 = 传送落点(自我在 S1)
    ΔP = P1 - P0  ==  Δ          ← 精确矢量，不是我猜的

有了 Δ 这个**非整数的精确矢量**，就能：
  · 在整段里找「恰好移动了 Δ」的三元组 → 基向量（|d|=1.000）被幅度排除
  · 用它交叉验证敌人 Transform（敌人原地不动，只有我方动）

流程（一轮约 60 s）
    复位 → A(整段) → 传送 → B(整段) → 走 E 0.6s → C(整段) → 传送 → D(整段)

用法
    py pos_vec.py                # 测 Δ 并列出同时满足「移动了 Δ」的候选
    py pos_vec.py --dir 2        # 换方向（0N 2E 4S 6W）
    py pos_vec.py --hold 0.8
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import nrtnet           # noqa: E402
import nrt_stick as S   # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_vec.json")
MAXB = 256 * 1024
SEG = (0x780dc0000000, 0x780dcc000000)
SPAWN = (4.0, -2.0, 2.8)
YSTAND = (-2.95, -1.90)
BOX_X = (-12.0, 12.0)
BOX_Z = (-8.0, 8.0)
T_RESET = (1024, 88)


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            return None
        if not b or len(b) != ln:
            return None
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def tri(a, idx):
    return np.stack([a[idx], a[idx + 1], a[idx + 2]], axis=1).astype(np.float64)


def teleport(R):
    import panel as P
    P.summon_enemy()
    time.sleep(1.0)


def main():
    import relaunch as R
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=int, default=2)
    ap.add_argument("--hold", type=float, default=0.6)
    ap.add_argument("--lo", default=hex(SEG[0]))
    ap.add_argument("--hi", default=hex(SEG[1]))
    a = ap.parse_args()
    lo, hi = int(a.lo, 16), int(a.hi, 16)

    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[vec] pid=%s 段 %#x-%#x (%.0f MB)  方向 %d hold %.2fs"
          % (N.pid(), lo, hi, (hi - lo) / 1048576.0, a.dir, a.hold))

    print("[vec] 复位")
    R.tap(*T_RESET)
    time.sleep(1.9)
    t0 = time.time()
    A = readseg(rd, lo, hi)
    print("[vec] A 读入 %.1fs" % (time.time() - t0))

    teleport(R)
    B = readseg(rd, lo, hi)
    print("[vec] B 读入（已传送）")

    print("[vec] 走 %d 方向 %.2fs" % (a.dir, a.hold))
    S.move_dir(act, a.dir, hold=a.hold)
    time.sleep(0.5)
    C = readseg(rd, lo, hi)
    print("[vec] C 读入（走完未传送）")

    teleport(R)
    D = readseg(rd, lo, hi)
    print("[vec] D 读入（再传送）")

    n = min(A.size, B.size, C.size, D.size)
    A, B, C, D = A[:n], B[:n], C[:n], D[:n]

    # 1) 找出「复位时=出生点，传送后变成合法站立坐标」的拷贝（敌人 Transform 候选）
    x, y, z = A[:-2], A[1:-1], A[2:]
    with np.errstate(invalid="ignore"):
        at_spawn = ((np.abs(x - SPAWN[0]) <= 0.05) & (np.abs(y - SPAWN[1]) <= 0.05)
                    & (np.abs(z - SPAWN[2]) <= 0.05))
        bx, by, bz = B[:-2], B[1:-1], B[2:]
        stand = ((by > YSTAND[0]) & (by < YSTAND[1])
                 & (np.abs(bx) < BOX_X[1]) & (np.abs(bz) < BOX_Z[1]))
        chg = (np.abs(bx - x) > 0.25) | (np.abs(bz - z) > 0.25)
    idx = np.nonzero(at_spawn & stand & chg)[0].astype(np.int64)
    print("\n[vec] 敌人 Transform 候选 %d 个" % idx.size)
    if idx.size == 0:
        print("[vec] 无候选（复位/传送失败？）")
        return 1
    vB, vC, vD = tri(B, idx), tri(C, idx), tri(D, idx)
    stay = np.linalg.norm(vC - vB, axis=1) < 0.05
    dp = vD - vB
    ndp = np.linalg.norm(dp, axis=1)
    print("  %-18s  %-26s 走时不动  传送后Δ" % "地址" if False else
          "  %-18s  %-26s 走时  |ΔP|" % ("地址", "传送落点"))
    for i in range(idx.size):
        print("  %#018x  (%7.3f,%7.3f,%7.3f)  %s  %.3f"
              % (lo + int(idx[i]) * 4, vB[i][0], vB[i][1], vB[i][2],
                 "静止" if stay[i] else "动", ndp[i]))

    good = np.nonzero(stay & (ndp > 0.25))[0]
    if good.size == 0:
        print("[vec] 没有「走时不跟着动、传送后跟着变」的拷贝")
        return 1
    i0 = int(good[0])
    P0, P1 = vB[i0], vD[i0]
    delta = P1 - P0
    print("\n[vec] ★ 传送落点  %s -> %s"
          % (tuple(round(v, 3) for v in P0), tuple(round(v, 3) for v in P1)))
    print("[vec] ★ 我方位移 Δ = (%+.4f, %+.4f, %+.4f)  |Δ|=%.4f  方位 %.1f°"
          % (delta[0], delta[1], delta[2], float(np.linalg.norm(delta)),
             math.degrees(math.atan2(delta[0], delta[2])) % 360))

    # 2) 用 Δ 去整段找「恰好移动了 Δ」的三元组
    dx = np.abs((B - A) - 0.0)             # 预留
    del dx
    m = delta.size
    for axis in range(3):
        print("[vec] Δ[%d] = %+.4f" % (axis, delta[axis]))

    a0 = tri(A, np.arange(0, n - 2, 1, dtype=np.int64)) if False else None
    del a0

    # 向量化：对每个起点 i，比较 A[i:i+3] 与 C[i:i+3]
    ax0, ay0, az0 = A[:-2], A[1:-1], A[2:]
    cx0, cy0, cz0 = C[:-2], C[1:-1], C[2:]
    with np.errstate(invalid="ignore"):
        ok = ((np.abs((cx0 - ax0) - delta[0]) < 0.06)
              & (np.abs((cy0 - ay0) - delta[1]) < 0.06)
              & (np.abs((cz0 - az0) - delta[2]) < 0.06))
        # 起点必须是合法站立坐标（排除基向量/四元数）
        plaus = ((ay0 > YSTAND[0]) & (ay0 < YSTAND[1])
                 & (np.abs(ax0) < BOX_X[1]) & (np.abs(az0) < BOX_Z[1]))
    sel = np.nonzero(ok & plaus)[0].astype(np.int64)
    print("\n[vec] 整段「起点合法站立 + 移动了 Δ」候选 %d 个" % sel.size)
    for i in sel[:30]:
        print("  %#018x  (%7.3f,%7.3f,%7.3f) -> (%7.3f,%7.3f,%7.3f)"
              % (lo + int(i) * 4, ax0[i], ay0[i], az0[i], cx0[i], cy0[i], cz0[i]))

    out = dict(pid=int(N.pid()), seg=[hex(lo), hex(hi)], t=time.time(),
               dir=a.dir, hold=a.hold,
               P0=[round(float(v), 4) for v in P0],
               P1=[round(float(v), 4) for v in P1],
               delta=[round(float(v), 4) for v in delta],
               enemy_addr=hex(lo + int(idx[i0]) * 4),
               cands=[dict(addr=hex(lo + int(i) * 4),
                           p0=[round(float(v), 4) for v in A[i:i + 3]],
                           p1=[round(float(v), 4) for v in C[i:i + 3]])
                      for i in sel[:80]])
    json.dump(out, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[vec] 写入 %s" % CACHE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
