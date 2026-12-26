#!/usr/bin/env python
"""用「改变敌人位置」做位置判据。

判据为什么可靠：
  训练场面板的「改变敌人位置」会把对手**瞬移到我身边**。如果某个字段存的是
  世界坐标，那么瞬移之后 opp 的这个字段应该 **变成 ≈ self 的同偏移字段值**。
  这是「A 分开 / B 重合」的硬判据，比任何单向差分都严格：
      pre:  |opp[off] - self[off]| > 50
      post: |opp[off] - self[off]| < 50
  同时 self 侧该字段不应变化（只有对手被传）。

只比 fighter table 本体 0x600 字节，候选极少，不会淹没在噪声里。

用法：py pos_tele.py [--len 0x600]
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import panel as P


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


def raw(rd, addr, n):
    r = rd.read_block(addr, n, chunk=256 * 1024)
    return r[0] if isinstance(r, tuple) else r


def f32(b):
    return np.frombuffer(b[:len(b) // 4 * 4], dtype="<f4").astype(np.float64)


def i32(b):
    return np.frombuffer(b[:len(b) // 4 * 4], dtype="<i4")


def bases(rd):
    """复位后重新定位 fighter 表，返回 (self_base, opp_base)。"""
    R.tap(1024, 88)
    time.sleep(1.6)
    S.read(validate=False, with_orbs=False)
    rec = S.load()
    return _addr(rec["self_cur"]) - 0x18, _addr(rec["opp_cur"]) - 0x18


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--len", default="0x600")
    args = ap.parse_args()
    n = int(args.len, 16) if args.len.startswith("0x") else int(args.len)

    rd, pid = reader()
    sb, ob = bases(rd)

    chk = i32(raw(rd, sb, 0x40))
    if chk[0x18 // 4] <= 0:
        raise SystemExit("!! base 校验失败 hp=%d" % int(chk[0x18 // 4]))
    print("pid %d  self %#x  opp %#x   hp=%d/%d\n" % (pid, sb, ob, chk[0x18 // 4], chk[0x20 // 4]))

    s0 = f32(raw(rd, sb, n))
    o0 = f32(raw(rd, ob, n))

    print("[teleport] 打开面板 → 改变敌人位置 → 关闭")
    P.summon_enemy()
    time.sleep(0.6)

    s1 = f32(raw(rd, sb, n))
    o1 = f32(raw(rd, ob, n))

    m = min(len(s0), len(o0))
    d0 = np.abs(o0[:m] - s0[:m])
    d1 = np.abs(o1[:m] - s1[:m])
    finite = np.isfinite(s0[:m]) & np.isfinite(o0[:m]) & np.isfinite(s1[:m]) & np.isfinite(o1[:m])
    small = np.abs(s0[:m]) < 20000

    hit = np.where(finite & small & (d0 > 50) & (d1 < 50))[0]
    print("\n=== 「分开 → 重合」候选: %d 个 ===" % len(hit))
    for i in hit:
        print("   +%#06x  self=%12.4f  opp: %12.4f -> %12.4f   (|Δ|: %.1f -> %.1f)"
              % (i * 4, s0[i], o0[i], o1[i], d0[i], d1[i]))
        nb = " ".join("%+.3f" % s0[j] for j in range(max(0, i - 3), min(m, i + 4)))
        print("        邻居 self:", nb)

    # 顺带：opp 侧「变化很大」的字段（不要求重合），供参考
    ch = np.where(finite & (np.abs(o1[:m] - o0[:m]) > 20))[0]
    print("\n=== opp 侧变化 >20 的字段: %d 个（前 25）===" % len(ch))
    for i in ch[:25]:
        print("   +%#06x  opp %12.4f -> %12.4f   self=%12.4f"
              % (i * 4, o0[i], o1[i], s0[i]))


if __name__ == "__main__":
    main()
