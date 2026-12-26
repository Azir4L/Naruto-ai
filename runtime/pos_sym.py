#!/usr/bin/env python
"""定位「自己 / 敌人」的世界坐标（同偏移对称法）—— 不读视觉。

原理：fighter 对象是同一套结构体的两个实例（血量都在 +0x18），
      所以**同一偏移 off** 在 self_base 与 opp_base 处是同语义字段。

三段信号：
  A  复位（双方分开）
  B  「改变敌人位置」→ 敌人被传送到我方身边
  C  我方按住方向键走一段（只有我动）

判定位置字段（X 或 Y 分量）必须同时满足：
  ① |A[self] - A[opp]| 大          （分开时两值不同）
  ② |B[self] - B[opp]| 小          （传送后两者重合）
  ③  B[self] ≈ A[self]             （我方没动，值不变）
  ④  |C[self] - B[self]| 大          （我走一步，值跟着变）

这四条一起过，几乎只可能是坐标分量。

用法：py pos_sym.py [--span 0x20000] [--dtype float|int]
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


def blk(rd, addr, nwords, dtype):
    """按块读（256KB 一块）。读不到填空。"""
    nbytes = nwords * 4
    kfmt = "<f4" if dtype == "float" else "<i4"
    buf = np.full(nwords, np.nan if dtype == "float" else 0.0, dtype=np.float64)
    CH = 256 * 1024
    for off in range(0, nbytes, CH):
        n = min(CH, nbytes - off)
        try:
            raw = rd.block_bin(addr + off, n)
        except Exception:
            continue
        a = np.frombuffer(raw, dtype=kfmt)
        m = min(len(a), n // 4)
        buf[off // 4: off // 4 + m] = a[:m]
    return buf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=lambda x: int(x, 0), default=0x20000)
    ap.add_argument("--dtype", choices=("float", "int"), default="float")
    ap.add_argument("--show", type=int, default=30)
    ap.add_argument("--dir", type=int, default=2)
    args = ap.parse_args()

    rd, pid = reader()
    sb, ob = bases()
    span = args.span
    n = span * 2 // 4
    off = np.arange(n, dtype=np.int64) * 4 - span
    print("pid %d  self %#x  opp %#x  gap %#x" % (pid, sb, ob, ob - sb))
    print("窗口 ±%#x（%d 槽，%.0f KB/趟）dtype=%s\n" % (span, n, n * 4 / 1024, args.dtype))

    act = ActClient()

    def snap_self():
        return blk(rd, sb - span, n, args.dtype)

    def snap_opp():
        return blk(rd, ob - span, n, args.dtype)

    R.tap(*P.HUD_RESET)
    time.sleep(1.4)
    As, Ao = snap_self(), snap_opp()
    print("A 复位快照")

    P.summon_enemy()
    time.sleep(1.4)
    Bs, Bo = snap_self(), snap_opp()
    print("B 敌人已传送")

    act.send("act1 %d" % args.dir)
    time.sleep(0.7)
    act.send("act1 8")
    time.sleep(0.35)
    Cs, Co = snap_self(), snap_opp()
    print("C 我方已移动\n")

    eps = 0.5 if args.dtype == "float" else 5
    sep = np.abs(As - Ao)
    meet = np.abs(Bs - Bo)
    self_hold = np.abs(Bs - As) <= eps
    self_move = np.abs(Cs - Bs) > eps

    cand = (sep > 50) & (meet < 5) & self_hold & self_move
    idx = np.where(cand)[0]
    print("=== 四条件全过: %d 个 ===" % len(idx))
    for i in idx[:args.show]:
        print("  %+#09x   A self=%10.3f opp=%10.3f (Δ%9.3f) | B self=%10.3f opp=%10.3f (Δ%6.3f) | C=%10.3f"
              % (off[i], As[i], Ao[i], sep[i], Bs[i], Bo[i], meet[i], Cs[i]))

    # 放松一点：只要「传送后重合」+「我方移动后变化」，不做分离约束
    loose = (meet < 5) & self_move & np.isfinite(Bs) & (np.abs(Bs) < 200000)
    li = np.where(loose)[0]
    print("\n=== 宽松（传送后重合 + 我方移动后变化）: %d 个 ===" % len(li))
    for i in li[:args.show]:
        print("  %+#09x   A self=%10.3f opp=%10.3f | B self=%10.3f opp=%10.3f | C self=%10.3f opp=%10.3f"
              % (off[i], As[i], Ao[i], Bs[i], Bo[i], Cs[i], Co[i]))


if __name__ == "__main__":
    main()
