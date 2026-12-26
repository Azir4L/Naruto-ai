#!/usr/bin/env python
"""读内存定位「自己 / 敌人」的世界坐标 —— 不用视觉（四重差分法）。

为什么之前的版本报出一堆假候选：
  A→B 之间的差异里混着「游戏自身的状态推进」（计时器、动画、UI 刷新），
  单靠「self 侧变了、opp 侧没变」会把所有一次性初始化的字段都捞进来。

这一版加两条硬约束：
  ① idle 噪声地板：不操作连拍两张，两张之间变过的槽一律不参与判断
  ② 回摆验证：移动之后不动 → 值必须保持；反向移动 → 值必须往回收
  （真位置字段一定满足「动则有、静则无、反向则回」这三点）

判据链：
  A0 --idle--> A1          noise = |A1-A0| > eps        （噪声地板）
  A1 --移动--> B           sig   = (|B-A1| > eps) & ~noise
  B  --idle--> C           hold  = |C-B| < eps           （保持）
  C  --反向--> D           back  = |D-B| > eps 且方向相反（回摆）
  最后：把 sig∩hold∩back 的槽打印出来，人工/启发式挑出 X/Y 成对的那两个。

用法：
  py pos_find2.py --span 2                 # ±2 MB
  py pos_find2.py --span 8 --dtype int     # 定点坐标
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import panel as P
import relaunch as R
from nrtnet import ActClient

POS_LIMIT = 20000.0     # 世界坐标上限（宽口径，宁可多留）
EPS = 0.25              # 判定「变了」的最小步长（float 单位）


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先跑 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def _addr(v):
    if isinstance(v, int):
        return v
    s = str(v)
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def bases():
    rec = S.load()
    return _addr(rec["self_cur"]) - 0x18, _addr(rec["opp_cur"]) - 0x18


def read_arr(rd, addr, nwords, dtype="float"):
    """分块块读（B 命令 60+ MB/s）。读不到的块标 NaN —— **不要**回退逐地址：

    1M 个地址逐地址读要 2000+ 次往返，必超时；而 B 命令偶尔 fail 的块
    （`read_block` 会填 0xFF，解析成 7e31 这种垃圾）直接把那一块钝掉就行，
    反正它本来也读不到。
    """
    nbytes = nwords * 4
    CH = 256 * 1024                       # MAXBIN
    buf = np.full(nwords, np.nan, dtype=np.float64)
    kfmt = "<f4" if dtype == "float" else "<i4"
    bad_chunks = 0
    for off in range(0, nbytes, CH):
        n = min(CH, nbytes - off)
        try:
            raw = rd.block_bin(addr + off, n)
        except Exception:
            bad_chunks += 1
            continue
        a = np.frombuffer(raw, dtype=kfmt)
        m = min(len(a), n // 4)
        buf[off // 4: off // 4 + m] = a[:m]
    if bad_chunks:
        print("    （%d 块不可读，已标 NaN）" % bad_chunks)
    return buf


def plausible(a, dtype):
    if dtype == "float":
        return np.isfinite(a) & (np.abs(a) < POS_LIMIT) & (np.abs(a) > 0.05)
    return np.isfinite(a) & (np.abs(a) < 1000000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=float, default=2.0, help="窗口半径 MB")
    ap.add_argument("--dtype", choices=("float", "int"), default="float")
    ap.add_argument("--dir", type=int, default=2, help="前进方向（默认 2=E）")
    ap.add_argument("--back", type=int, default=None, help="反向方向（默认 dir+4 %% 8）")
    ap.add_argument("--show", type=int, default=40)
    args = ap.parse_args()
    back = args.back if args.back is not None else (args.dir + 4) % 8

    rd, pid = reader()
    sb, ob = bases()
    gap = ob - sb
    span_b = int(args.span * 1024 * 1024)
    n = span_b * 2 // 4
    lo = sb - span_b
    off = np.arange(n, dtype=np.int64) * 4 - span_b
    print("pid %d  self %#x  opp %#x  gap %#x" % (pid, sb, ob, gap))
    print("窗口 ±%.1f MB（%d 槽，%.1fs/趟）\n" % (args.span, n, n * 4 / 64e6))

    act = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(1.3)

    t = time.time()
    A0 = read_arr(rd, lo, n, args.dtype)
    print("A0  %.2fs" % (time.time() - t))

    time.sleep(0.9)
    A1 = read_arr(rd, lo, n, args.dtype)
    noise = np.abs(A1 - A0) > EPS
    print("idle 噪声地板: %d 槽（%.3f%%）" % (int(noise.sum()), noise.mean() * 100))

    act.send("act1 %d" % args.dir)
    time.sleep(0.7)
    act.send("act1 8")
    time.sleep(0.30)
    B = read_arr(rd, lo, n, args.dtype)
    moved = np.abs(B - A1) > EPS
    print("移动后变化: %d 槽；扣掉噪声后 signal %d 槽"
          % (int(moved.sum()), int((moved & ~noise).sum())))

    time.sleep(0.9)
    C = read_arr(rd, lo, n, args.dtype)
    hold = np.abs(C - B) <= EPS
    print("静置保持: %d 槽" % int(hold.sum()))

    act.send("act1 %d" % back)
    time.sleep(0.7)
    act.send("act1 8")
    time.sleep(0.30)
    D = read_arr(rd, lo, n, args.dtype)
    went_back = (np.abs(D - B) > EPS) & (np.abs(D - A1) < np.abs(D - B))
    print("反向回摆: %d 槽\n" % int(went_back.sum()))

    cand = plausible(A1, args.dtype) & moved & ~noise & hold & went_back
    idx = np.where(cand)[0]
    print("=== 四重验证全过的槽: %d 个 ===" % len(idx))
    for i in idx[:args.show]:
        j = i + gap // 4
        oc = A1[j] if j < n else float("nan")
        print("  %+#09x  A0=%11.4f A1=%11.4f  B=%11.4f  C=%11.4f  D=%11.4f   |opp(A1)=%11.4f"
              % (off[i], A0[i], A1[i], B[i], C[i], D[i], oc))

    # 找成对的 X/Y：同一 base 附近 ±16 字节内的两个候选
    if len(idx) >= 2:
        print("\n=== 相邻候选对（可能是 (x, y) 结构，= 位置向量）===")
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                if 0 < off[idx[b]] - off[idx[a]] <= 64:
                    i, j = idx[a], idx[b]
                    print("  %+#09x / %+#09x  Δ=%d  值 A1=(%.3f, %.3f) B=(%.3f, %.3f)"
                          % (off[i], off[j], off[j] - off[i], A1[i], A1[j], B[i], B[j]))


if __name__ == "__main__":
    main()
