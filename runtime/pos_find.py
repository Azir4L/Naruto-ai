#!/usr/bin/env python
"""读内存定位「自己/敌人」的世界坐标 —— 不用视觉。

核心思路（利用了 fighter table 的对称性）：
  1. 我方 table 与对手 table **布局完全相同**，只是基址差一个已知常量
     （实测 self 0x7da722d3f420 / opp 0x7da722ddb420，差 0x9C000，重启会变但同进程恒定）。
     所以「同一偏移 off」在两个 table 里是同语义字段 —— 血量 +0x18 就是这么来的。
  2. 三段快照：
       A  复位后（双方分开）
       B  我方按住方向键移动 0.6 s 后（只有我方位置变）
       C  面板「改变敌人位置」后（对手被传送到我方身边）
  3. 判据（三条同时成立才算）：
       ① |A->B| 在 self_base+off 处有变化          → 我方移动会写这个字段
       ② |A->B| 在 opp_base+off 处**不变**          → 不是全局时钟/相机
       ③ C 时刻 opp_base+off 的值 ≈ self_base+off   → 传送后两者重合（几乎无法伪装的信号）

用法：
  py pos_find.py --span 4          # ±4 MB 窗口
  py pos_find.py --span 16 --show 40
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

POS_LIMIT = 3000.0
MIN_ABS = 0.01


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


def read_f32_arr(rd, addr, nwords, chunk=480):
    """优先走 `B` 二进制块读（20~68 MB/s）；失败才退回逐地址 `F`。

    逐地址模式下 nrtread 单次最多 512 个地址（设备侧 MAXA），所以 chunk ≤ 480；
    但 4 MB 窗口 = 200 万地址，逐地址要 4370 次往返，容易超时 → 块读是正路。
    """
    nbytes = nwords * 4
    try:
        raw, bad = rd.read_block(addr, nbytes)
        if raw and len(raw) >= nbytes:
            a = np.frombuffer(raw[:nbytes], dtype="<f4").astype(np.float64)
            return a
    except Exception as e:
        print("  [block] 失败，回退逐地址: %s" % e)

    out = np.empty(nwords, dtype=np.float64)
    i = 0
    while i < nwords:
        n = min(chunk, nwords - i)
        vals = rd.read_f32([addr + 4 * (i + k) for k in range(n)])
        got = len(vals)
        out[i:i + got] = [np.nan if v is None else v for v in vals]
        if got < n:
            out[i + got:i + n] = np.nan
        i += n
    return out


def plausible(a):
    return np.isfinite(a) & (np.abs(a) < POS_LIMIT) & (np.abs(a) > MIN_ABS)


def snap(rd, lo, nwords):
    return read_f32_arr(rd, lo, nwords)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=float, default=4.0, help="窗口半径 MB")
    ap.add_argument("--show", type=int, default=30)
    ap.add_argument("--dir", type=int, default=4, help="移动方向索引 0..7")
    args = ap.parse_args()

    rd, pid = reader()
    sb, ob = bases()
    gap = ob - sb
    print("pid %d\nself base %#x\nopp  base %#x\nbase gap  %#x (%d)\n" % (pid, sb, ob, gap, gap))

    span_b = int(args.span * 1024 * 1024)
    n = span_b * 2 // 4
    lo = sb - span_b
    off = np.arange(n, dtype=np.int64) * 4 - span_b      # 相对 self base 的偏移

    act = ActClient()

    # --- A ---
    R.tap(*P.HUD_RESET)
    time.sleep(1.3)
    A = snap(rd, lo, n)
    print("A 快照完成（复位后）")

    # --- B: 只移动我方 ---
    act.send("act1 %d" % args.dir)
    time.sleep(0.65)
    act.send("act1 8")
    time.sleep(0.35)
    B = snap(rd, lo, n)
    print("B 快照完成（我方移动 %d）" % args.dir)

    dAB = np.abs(B - A)
    okAB = plausible(A) & plausible(B)

    # 同一 off 在 opp table 的对应槽
    idx_opp = np.arange(n, dtype=np.int64) + gap // 4
    in_range = idx_opp < n
    dAB_opp = np.full(n, np.inf)
    dAB_opp[in_range] = np.abs(B[idx_opp[in_range]] - A[idx_opp[in_range]])

    cand = np.where(okAB & (dAB > 0.5) & (dAB_opp < 0.05))[0]
    print("① self 侧变了 / ② opp 侧没变  候选: %d 个" % len(cand))

    # --- C: 把对手传送到我方身边 ---
    P.summon_enemy()
    time.sleep(1.4)
    C = snap(rd, lo, n)
    print("C 快照完成（对手被传送到附近）\n")

    rows = []
    for i in cand:
        offs = int(off[i])
        ov = C[i]
        j = i + gap // 4
        if j >= n:
            continue
        oc = C[j]
        if not (np.isfinite(ov) and np.isfinite(oc)):
            continue
        if not (abs(ov) < POS_LIMIT and abs(oc) < POS_LIMIT):
            continue
        dist = abs(ov - oc)
        rows.append((dist, offs, A[i], B[i], C[i], A[j], B[j], C[j]))

    rows.sort(key=lambda r: r[0])
    print("=== ③ 传送后 self≈opp 的候选（按差值升序）: %d 个 ===" % len(rows))
    for dist, offs, a1, b1, c1, a2, b2, c2 in rows[:args.show]:
        print("  %+#09x  self(A %9.3f → B %9.3f → C %9.3f)   opp(A %9.3f → B %9.3f → C %9.3f)  ΔC=%.4f"
              % (offs, a1, b1, c1, a2, b2, c2, dist))

    if rows:
        print("\n最佳候选（写进 models/pos_field.json 用）: self_base%+#x" % rows[0][1])
    else:
        print("\n没找到：需要扩 --span，或位置不在 fighter table 邻域（可能在 Transform 子对象里）")


if __name__ == "__main__":
    main()
