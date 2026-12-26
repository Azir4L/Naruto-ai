"""pos_win.py —— 从敌人坐标地址出发，在它周围的小窗口里找「我方坐标」

为什么换这条路
--------------
`pos_val.py` 已经证明：单击复位后敌人恒在 `(4.0, -2.0, 2.8)`，按值搜能在
30~80 s 内定位到它的 float32 三元组（`0x780db7843158`）。但找「我方」一直失败：
全堆按值搜候选上万，三重门筛不掉特效与计时器；按 W 位移最大又每次选到不同地址。

本脚本的前提是：**敌人与我方在同一场战斗里，坐标极可能落在同一块连续结构内**
（同一 arena/battle 对象，或相邻的 Transform 数组）。所以不再全堆扫，而是：
  1. 复位 → 按值搜敌人 → 得到 `opp_addr`（已跑通的现成流程）
  2. 读 `opp_addr ± SPAN` 窗口，枚举所有「站立带」float32 三元组
  3. 按 W 1.2 s，再读同窗口，记下每个三元组的位移
  4. 位移合理的那个就是我方（窗口很小，一次读完即可，不必扫 176 MB）

用法
----
    py pos_win.py                # 复位 → 搜敌人 → 窗口分析 → 按 W 复测
    py pos_win.py --span 16384   # 扩大窗口
    py pos_win.py --no-scan      # 复用 models/pos_field.json 的 opp_cur
"""
import argparse
import json
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
OUT = os.path.join(HERE, "..", "models", "pos_win.json")

YBAND = (-2.80, -1.40)
XBAND = (-12.0, 12.0)
ZBAND = (-9.0, 9.0)


def _addr(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def read3(rd, addr):
    buf = rd.block_bin(addr, 12)
    if not buf or len(buf) < 12:
        return None
    return struct.unpack("<3f", buf[:12])


def window_triples(rd, center, span):
    """读 center±span 窗口，返回 {addr: (x,y,z)}（只保留站立带内的）"""
    lo = center - span
    n = span * 2
    buf = rd.block_bin(lo, n)
    if not buf:
        return {}
    a = np.frombuffer(buf[:len(buf) // 4 * 4], dtype="<f4")
    if a.size < 3:
        return {}
    x, y, z = a[:-2], a[1:-1], a[2:]
    m = ((y > YBAND[0]) & (y < YBAND[1])
         & (x > XBAND[0]) & (x < XBAND[1])
         & (z > ZBAND[0]) & (z < ZBAND[1]))
    return {lo + int(i) * 4: (float(x[i]), float(y[i]), float(z[i]))
            for i in np.nonzero(m)[0]}


def locate_opp(rd, tol=0.06, max_mb=2600):
    """复位 + 按值搜敌人，返回 (addr, pos) 或 (0, None)"""
    import relaunch as R
    import pos_val as V

    R.tap(1024, 88)
    time.sleep(1.7)
    tgt = (4.0, -2.0, 2.8)
    pid = int(R.pid())
    rows, tot = V.segs(pid, max_mb)
    print("[win] 复位完成，按 %s 搜敌人：%d 段 / %.0f MB"
          % (tgt, len(rows), tot / 1048576.0))
    found = []
    t0 = time.time()
    for i, (lo, ln, nm) in enumerate(rows):
        if V.scan(rd, lo, ln, tgt, tol, found):
            break
        if i % 12 == 0:
            print("   %d/%d 段  命中 %d  %.0fs"
                  % (i, len(rows), len(found), time.time() - t0))
    print("[win] 初筛 %d 个  %.1fs" % (len(found), time.time() - t0))

    kept = []
    for a in found:
        v = read3(rd, a)
        if v and abs(v[0] - 4.0) < 0.2 and abs(v[2] - 2.8) < 0.2:
            kept.append((a, v))
    print("[win] 复读仍在目标位 %d 个" % len(kept))
    if not kept:
        return 0, None
    a, v = kept[0]
    print("[win] 敌人坐标 %#x = (%.3f, %.3f, %.3f)" % (a, v[0], v[1], v[2]))
    return a, v


def run(span=4096, use_cache=False, press="W"):
    import nrtnet
    import nrt_stick as S
    import nrtread

    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)

    opp = 0
    if use_cache and os.path.exists(CACHE):
        d = json.load(open(CACHE, encoding="utf-8"))
        opp = _addr(d.get("opp_cur") or d.get("opp_t") or 0)
        v = read3(rd, opp) if opp else None
        print("[win] 复用缓存 opp=%#x -> %s" % (opp, v))
        if not v or abs(v[0] - 4.0) > 0.4:
            print("[win] 缓存已失效，重新搜")
            opp = 0

    if not opp:
        opp, _ = locate_opp(rd)
        if not opp:
            print("[win] 找不到敌人坐标，退出")
            return None
        d = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
        d["opp_cur"] = hex(opp)
        d["opp_t"] = hex(opp)
        json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("\n[win] 窗口 %#x ± %d B" % (opp, span))
    A = window_triples(rd, opp, span)
    print("[win] 站立带三元组 %d 个" % len(A))
    for a in sorted(A):
        p = A[a]
        print("   %#014x  (%6.3f,%6.3f,%6.3f)  Δ=%+d%s"
              % (a, p[0], p[1], p[2], a - opp,
                 "  ← 敌人" if abs(a - opp) < 4 else ""))
    if not A:
        print("[win] 窗口内没有站立带三元组，试试 --span 更大")
        return None

    act.send("move 0")          # W
    time.sleep(1.2)
    act.send("move 8")
    time.sleep(0.45)
    B = window_triples(rd, opp, span)

    print("\n[win] 按 W 1.2s 后：")
    rows = []
    for a in sorted(set(A) & set(B)):
        d = tuple(B[a][i] - A[a][i] for i in range(3))
        mag = (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5
        if mag < 0.05:
            continue
        rows.append(dict(addr=hex(a), before=list(A[a]), after=list(B[a]),
                         d=list(d), mag=mag,
                         is_opp=abs(a - opp) < 4))
        print("   %#014x  (%6.3f,%6.3f,%6.3f) -> (%6.3f,%6.3f,%6.3f)  |d|=%.3f  %s"
              % (a, A[a][0], A[a][1], A[a][2], B[a][0], B[a][1], B[a][2], mag,
                 "★ 敌人本身" if abs(a - opp) < 4 else ""))
    if not rows:
        print("   （窗口内没有任何三元组移动）→ 我方不在这个窗口内")

    rows.sort(key=lambda r: -r["mag"])
    json.dump(dict(opp=hex(opp), span=span, t=time.time(), moved=rows,
                   all_candidates={hex(a): list(p) for a, p in A.items()}),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[win] 写入 %s" % OUT)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=int, default=4096)
    ap.add_argument("--no-scan", action="store_true")
    a = ap.parse_args()
    run(span=a.span, use_cache=a.no_scan)
