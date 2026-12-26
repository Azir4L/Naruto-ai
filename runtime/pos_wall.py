"""pos_wall.py —— 用「撞墙产生的巨大位移」找我方世界坐标

为什么这次判据不会被基向量骗
----------------------------
之前用「走 1 秒 ≈ 位移 1.0」做判据，结果 4700 万个候选里 330 个「四向全对」，
全是 (0,0,±1)/(±1,0,0) 这类**单位基向量 / 四元数分量** —— 布尔或小幅度判据拦不住。

本轮改用**撞墙**：
  · 从 +x 墙走到 -x 墙，我方位移 = 场地全宽 ≈ **15.3**（由「改变敌人位置」落点实测：
    +x 墙落点 x=7.6932、-x 墙落点 x=-7.6068，极差 15.300）
  · 这个幅度远超任何基向量（|d|≈1）、特效抖动（|d|<0.3）、计时器（|d|<100 但无方向性）
  · 同时要求 |Δy| 很小（沿墙走不掉高度）、起点在站立带内

流程（约 40 s）
    复位 → 走 D 3 s 顶 +x 墙 → 整段快照 A → 走 A 5 s 顶 -x 墙 → 整段快照 B
    → 找 |Δx| ∈ (14.5,16.0) 且 |Δy|<0.35 且起点 y∈站立带 的三元组

用法
    py pos_wall.py
    py pos_wall.py --check        # 复核缓存地址
"""
import argparse
import json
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

CACHE = os.path.join(HERE, "..", "models", "pos_self.json")
MAXB = 256 * 1024
SEG = (0x780dc0000000, 0x780dcc000000)
T_RESET = (1024, 88)
WIDTH = 15.30
YSTAND = (-2.60, -1.55)
BOX_X = (-14.0, 14.0)
BOX_Z = (-10.0, 10.0)


def rd3(rd, a):
    import struct
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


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


def main():
    import relaunch as R
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default=hex(SEG[0]))
    ap.add_argument("--hi", default=hex(SEG[1]))
    a = ap.parse_args()
    lo, hi = int(a.lo, 16), int(a.hi, 16)

    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[wall] pid=%s 段 %#x-%#x (%.0f MB)" % (N.pid(), lo, hi,
                                                  (hi - lo) / 1048576.0))

    print("[wall] 复位")
    R.tap(*T_RESET)
    time.sleep(2.0)

    print("[wall] 走 D 3.0 s → 顶 +x 墙")
    S.move_dir(act, 2, hold=3.0)
    time.sleep(0.9)
    A = readseg(rd, lo, hi)
    if A is None:
        print("[wall] A 读失败")
        return 1

    print("[wall] 走 A 5.0 s → 顶 -x 墙")
    S.move_dir(act, 6, hold=5.0)
    time.sleep(0.9)
    B = readseg(rd, lo, hi)
    if B is None:
        print("[wall] B 读失败")
        return 1

    n = min(A.size, B.size)
    A, B = A[:n], B[:n]
    ax, ay, az = A[:-2], A[1:-1], A[2:]
    bx, by, bz = B[:-2], B[1:-1], B[2:]
    dx, dy, dz = bx - ax, by - ay, bz - az
    with np.errstate(invalid="ignore"):
        okx = (np.abs(dx) > WIDTH - 0.8) & (np.abs(dx) < WIDTH + 0.8)
        ok = (okx & (np.abs(dy) < 0.35) & (np.abs(dz) < 1.2)
              & (ay > YSTAND[0]) & (ay < YSTAND[1])
              & (np.abs(ax) < BOX_X[1]) & (np.abs(az) < BOX_Z[1]))
    sel = np.nonzero(ok)[0].astype(np.int64)
    print("\n[wall] |Δx|≈%.1f 且站立带内的候选 %d 个" % (WIDTH, sel.size))

    rows = []
    for i in sel[:60]:
        rows.append(dict(addr=lo + int(i) * 4,
                         a=[round(float(v), 4) for v in A[i:i + 3]],
                         b=[round(float(v), 4) for v in B[i:i + 3]],
                         d=[round(float(v), 4) for v in (dx[i], dy[i], dz[i])]))
    for r in rows:
        print("  %#018x  (%8.3f,%7.3f,%8.3f) -> (%8.3f,%7.3f,%8.3f)  Δ=(%+.2f,%+.2f,%+.2f)"
              % (r["addr"], r["a"][0], r["a"][1], r["a"][2],
                 r["b"][0], r["b"][1], r["b"][2],
                 r["d"][0], r["d"][1], r["d"][2]))

    if not rows:
        json.dump(dict(pid=int(N.pid()), t=time.time(), rows=[]),
                  open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("[wall] 无候选")
        return 1

    json.dump(dict(pid=int(N.pid()), seg=[hex(lo), hex(hi)], t=time.time(),
                   width=WIDTH, rows=rows),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[wall] 写入 %s（%d 个候选，未自动定选）" % (CACHE, len(rows)))

    # 立刻做一次原地复核：不动 → 值应不变；走 1 s → 应回到中间
    print("\n[wall] 复核每 4 个候选：静置 1.0 s 是否不变、走 D 1.0 s 是否右移")
    for r in rows[:8]:
        ad = r["addr"] if isinstance(r["addr"], int) else int(r["addr"], 16)
        v0 = rd3(rd, ad)
        time.sleep(1.0)
        v1 = rd3(rd, ad)
        S.move_dir(act, 2, hold=1.0)
        time.sleep(0.5)
        v2 = rd3(rd, ad)
        if not (v0 and v1 and v2):
            continue
        s = max(abs(v1[k] - v0[k]) for k in range(3))
        m = v2[0] - v1[0]
        print("  %#018x 静置变化 %.3f  走D后 Δx=%+.3f  %s"
              % (ad, s, m, "★" if s < 0.05 and abs(m) > 0.4 else ""))
    return 0


def check():
    d = json.load(open(CACHE, encoding="utf-8"))
    if not d.get("self_addr"):
        print("[wall] 缓存里没有 self_addr：%s" % json.dumps(d, ensure_ascii=False)[:300])
        return 1
    rd = nrtread.open_reader()
    a = int(d["self_addr"], 16)
    print("[wall] self=%#x 缓存 %s 实时 %s" % (a, d.get("pos"), rd3(rd, a)))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    sys.exit(check() if args.check else main())
