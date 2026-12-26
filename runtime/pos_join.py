"""pos_join.py —— 用「改变敌人位置」把对手传送到我身边，反推我方坐标

思路（目前唯一带「外部真值」的路线）
-----------------------------------
`pos_val.py` 已用「召唤后必须移动」证明敌人坐标地址是真的。既然面板的
「改变敌人位置」把对手瞬移到我方身边，那么：

    敌人传送后的新坐标 P ≈ 我方坐标 ± 1~2 个身位

这是一条**独立于按键的数值先验**。之前所有找「我方」的路线只靠「按键后动没动」
这一条判据——特效、计时器、相机、插值缓冲区、方向基向量全都能满足它（本轮实测
327730 个候选里有 330 个「四向全对」，全都是 (0,0,±1)/(±1,0,0) 这类基向量）。
加上空间先验后，候选压到可人工核对的数量。

流程
----
 1. 单击复位 (1024,88) → 敌人回 (4.0,-2.0,2.8)
 2. 全匿名 rw 段按值搜敌人 → opp_addr（已验证的方法）
 3. 开面板 (72,504) → 「改变敌人位置」(1085,390)，无效再试 (1085,490)
 4. 关面板 (1344,392) → 读 opp_addr → 敌人新位置 P
 5. 敌人所在段内扫 |x-P.x|<NEAR 且 |z-P.z|<NEAR 的三元组
 6. W 1.0 s → 整段快照 → 留 |dy|<0.15、位移合理
 7. S 1.0 s → 留 W/S 反平行 >145°
 8. 按「距敌距离」升序输出

用法
    py pos_join.py
    py pos_join.py --verify
"""
import argparse
import json
import math
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import nrtnet           # noqa: E402
import nrt_stick as S   # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_self.json")
MAXB = 256 * 1024
OPP_T = (4.0, -2.0, 2.8)
NEAR = 2.5
YB = (-3.30, -0.50)

T_RESET = (1024, 88)
T_PANEL = (72, 504)
T_CLOSE = (1344, 392)
T_MOVE1 = (1085, 390)
T_MOVE2 = (1085, 490)


def _addr(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def readsegs():
    import relaunch as R
    pid = N.pid()
    out = R.su("cat /proc/%s/maps" % pid).stdout or ""
    segs = []
    for line in out.splitlines():
        q = line.split()
        if len(q) < 2 or "rw" not in q[1]:
            continue
        if len(q) > 5 and q[5].startswith("/"):
            continue
        try:
            lo, hi = [int(x, 16) for x in q[0].split("-")]
        except Exception:
            continue
        sz = hi - lo
        if sz < 16 * 1024 * 1024 or sz > 512 * 1024 * 1024:
            continue
        segs.append((sz, lo, hi))
    segs.sort(reverse=True)
    return pid, segs


def readseg(rd, lo, hi, chunk=MAXB):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(chunk, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            b = None
        if not b or len(b) != ln:
            return None
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def r3(rd, a):
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def press(act, direction, hold=1.0, settle=0.30):
    S.move_dir(act, direction, hold=hold, settle=0.0)
    time.sleep(settle)


def find_opp(rd, segs, target=OPP_T):
    for sz, lo, hi in segs:
        a = readseg(rd, lo, hi)
        if a is None:
            continue
        x, y, z = a[:-2], a[1:-1], a[2:]
        with np.errstate(invalid="ignore"):
            m = ((np.abs(x - target[0]) <= 0.08) & (np.abs(y - target[1]) <= 0.08)
                 & (np.abs(z - target[2]) <= 0.08))
        hit = np.nonzero(m)[0]
        if hit.size:
            i = int(hit[0])
            return lo, hi, lo + i * 4, tuple(float(a[i + k]) for k in range(3))
    return 0, 0, 0, None


def main():
    import relaunch as R
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    pid, segs = readsegs()
    print("[join] pid=%s  匿名 rw 大段 %d 个" % (pid, len(segs)))

    print("[join] 单击复位 → 敌人回初始位")
    R.tap(*T_RESET)
    time.sleep(1.8)
    lo, hi, opp, ov = find_opp(rd, segs)
    if not opp:
        print("[join] 找不到敌人，终止")
        return 1
    print("[join] 敌人 = %#x %s  段 %#x-%#x"
          % (opp, tuple(round(v, 3) for v in ov), lo, hi))

    print("[join] 开面板 → 改变敌人位置")
    R.tap(*T_PANEL)
    time.sleep(1.0)
    R.tap(*T_MOVE1)
    time.sleep(1.2)
    v1 = r3(rd, opp)
    print("[join]   点 %s 后敌人 = %s"
          % (T_MOVE1, tuple(round(x, 3) for x in v1) if v1 else None))
    moved = bool(v1) and (abs(v1[0] - ov[0]) > 0.4 or abs(v1[2] - ov[2]) > 0.4)
    if not moved:
        R.tap(*T_MOVE2)
        time.sleep(1.2)
        v2 = r3(rd, opp)
        print("[join]   点 %s 后敌人 = %s"
              % (T_MOVE2, tuple(round(x, 3) for x in v2) if v2 else None))
        if v2 and (abs(v2[0] - ov[0]) > 0.4 or abs(v2[2] - ov[2]) > 0.4):
            moved, v1 = True, v2
    R.tap(*T_CLOSE)
    time.sleep(0.8)
    if not moved:
        print("[join] 敌人没被传送（面板坐标可能已变）→ 退回按键路线 pos_full.py")
        return 2

    P = v1
    print("[join] ★ 敌人传送到 %s → 我方必在其 %.1f 身位内"
          % (tuple(round(x, 3) for x in P), NEAR))

    arr = readseg(rd, lo, hi)
    if arr is None:
        return 1
    x, y, z = arr[:-2], arr[1:-1], arr[2:]
    with np.errstate(invalid="ignore"):
        m = ((np.abs(x - P[0]) <= NEAR) & (np.abs(z - P[2]) <= NEAR)
             & (y > YB[0]) & (y < YB[1]))
    idx = np.nonzero(m)[0].astype(np.int64)
    print("[join] 敌人附近候选 %d 个" % idx.size)
    if idx.size == 0:
        return 1
    A0 = np.stack([arr[idx], arr[idx + 1], arr[idx + 2]], axis=1).astype(np.float64)
    del arr

    print("\n[join] W 1.0 s")
    press(act, 0, 1.0)
    arr = readseg(rd, lo, hi)
    if arr is None:
        return 1
    AW = np.stack([arr[idx], arr[idx + 1], arr[idx + 2]], axis=1).astype(np.float64)
    del arr
    print("[join] S 1.0 s")
    press(act, 4, 1.0)
    arr = readseg(rd, lo, hi)
    if arr is None:
        return 1
    AS = np.stack([arr[idx], arr[idx + 1], arr[idx + 2]], axis=1).astype(np.float64)
    del arr

    dW, dS = AW - A0, AS - AW
    nW = np.linalg.norm(dW, axis=1)
    nS = np.linalg.norm(dS, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ang = np.degrees(np.arccos(np.clip(
            np.einsum("ij,ij->i", dW, dS) / (nW * nS + 1e-9), -1.0, 1.0)))
    ok = ((nW > 0.20) & (nW < 8.0) & (nS > 0.15) & (nS < 8.0)
          & (np.abs(dW[:, 1]) < 0.15) & (np.abs(dS[:, 1]) < 0.15)
          & (ang > 145.0))
    ok = np.nan_to_num(ok.astype(np.float32)) > 0
    sel = np.nonzero(ok)[0]
    print("[join] 通过 %d 个" % sel.size)

    dist = np.hypot(A0[:, 0] - P[0], A0[:, 2] - P[2])
    rows = []
    for i in sel:
        rows.append(dict(addr=lo + int(idx[i]) * 4,
                         p0=[round(float(v), 3) for v in A0[i]],
                         pw=[round(float(v), 3) for v in AW[i]],
                         ps=[round(float(v), 3) for v in AS[i]],
                         dW=[round(float(v), 3) for v in dW[i]],
                         dS=[round(float(v), 3) for v in dS[i]],
                         nW=round(float(nW[i]), 3), nS=round(float(nS[i]), 3),
                         ang=round(float(ang[i]), 1),
                         dist=round(float(dist[i]), 3)))
    rows.sort(key=lambda r: (r["dist"], -r["ang"]))
    print("\n  %-18s  距敌  |dW|  |dS|  W/S   起点" % "地址")
    for r in rows[:25]:
        print("  %#018x %5.2f %5.2f %5.2f %6.1f  %s"
              % (r["addr"], r["dist"], r["nW"], r["nS"], r["ang"], tuple(r["p0"])))

    if not rows:
        json.dump(dict(pid=pid, seg=[hex(lo), hex(hi)], opp=hex(opp),
                       opp_tele=[round(v, 3) for v in P], rows=[]),
                  open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        return 1

    best = rows[0]
    print("\n[join] 选定 self = %#x  起点 %s" % (best["addr"], tuple(best["p0"])))
    json.dump(dict(self_addr="%#x" % best["addr"], pos=best["ps"], start=best["p0"],
                   dW=best["dW"], dS=best["dS"], nW=best["nW"], nS=best["nS"],
                   ang=best["ang"], dist=best["dist"], opp_tele=list(P),
                   pid=pid, seg=[hex(lo), hex(hi)], t=time.time(), rows=rows[:40]),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[join] 写入 %s" % CACHE)
    return 0


def verify():
    if not os.path.exists(CACHE):
        print("先跑 py pos_join.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = _addr(d["self_addr"])
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[verify] self=%#x 记录 %s" % (a, tuple(d["pos"])))
    res = {}

    def A(x, y):
        if not (res.get(x) and res.get(y)):
            return
        u, v = res[x], res[y]
        nu = math.sqrt(sum(t * t for t in u))
        nv = math.sqrt(sum(t * t for t in v))
        if nu < 1e-6 or nv < 1e-6:
            print("  %s/%s 位移为 0" % (x, y))
            return
        c = sum(u[i] * v[i] for i in range(3)) / (nu * nv)
        print("  %s/%s 夹角 %.1f°"
              % (x, y, math.degrees(math.acos(max(-1.0, min(1.0, c))))))

    for nm, ix in (("W", 0), ("S", 4), ("A", 6), ("D", 2), ("W2", 0)):
        p0 = r3(rd, a)
        press(act, ix, 1.0)
        p1 = r3(rd, a)
        if not (p0 and p1):
            print("  %-2s 读失败" % nm)
            continue
        dd = tuple(p1[i] - p0[i] for i in range(3))
        res[nm] = dd
        print("  %-2s d=(%+5.2f,%+5.2f,%+5.2f) |d|=%.2f  ->  %s"
              % (nm, dd[0], dd[1], dd[2], math.sqrt(sum(v * v for v in dd)),
                 tuple(round(x, 2) for x in p1)))
    A("W", "S"); A("A", "D"); A("W", "D"); A("W", "W2")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    sys.exit(verify() if a.verify else main())
