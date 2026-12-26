#!/usr/bin/env python
"""验证 fighter table 里几组「self/opp 数值不同」的 float 是否是坐标。

从 pos_pair.py 的对称对比里冒出三组可疑值：
    +0x027c  self=-456.00003   opp= 418.00000
    +0x03dc  self=-548.00000   opp= 510.00000
    +0x053c  self=(-569.0, 320.0)   opp=( 547.0, 295.0)

全是整数级干净值，且 self/opp 相差 874 / 1058 / 1116 —— 很像世界坐标的 X。

本脚本做方向性 + 幅度测试：
    home → E → E → W → W → home
看哪一组是「双向回摆且幅度对称」，哪一组只是「镜像常量」。

用法：py pos_check.py [--steps 0.7]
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
from nrtnet import ActClient

CAND = [
    ("A.x", 0x027C), ("A.y", 0x0280), ("A.z", 0x0284),
    ("B.x", 0x03DC), ("B.y", 0x03E0), ("B.z", 0x03E4),
    ("C.x", 0x053C), ("C.y", 0x0540), ("C.z", 0x0544),
    ("mirror", 0x024C), ("mirror2", 0x0274),
    ("hpmax", 0x0020), ("hp", 0x0018),
]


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


def grab(rd, base):
    raw = rd.read_block(base, 0x600, chunk=256 * 1024)
    raw = raw[0] if isinstance(raw, tuple) else raw
    return np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4").astype(np.float64)


def move(act, idx, secs):
    act.send("act1 %d" % idx)
    time.sleep(secs)
    act.send("act1 8")
    time.sleep(0.30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=float, default=0.70)
    args = ap.parse_args()

    rd, pid = reader()
    act = ActClient()

    # ★ 复位会重建 fighter 对象，所以必须「先复位、再取基址」，顺序错了读到全 0。
    R.tap(1024, 88)
    time.sleep(1.6)
    S.read(validate=False, with_orbs=False)      # 触发重新定位并刷新缓存
    rec = S.load()
    sb = _addr(rec["self_cur"]) - 0x18
    ob = _addr(rec["opp_cur"]) - 0x18
    print("pid %d  self %#x  opp %#x\n" % (pid, sb, ob))

    probe = np.frombuffer(
        (lambda r: r[0] if isinstance(r, tuple) else r)(rd.read_block(sb, 0x600, chunk=256 * 1024)),
        dtype="<i4")
    if probe[0x18 // 4] <= 0:
        raise SystemExit("!! 基址 hp=%d，fighter 搬了，先重定位" % int(probe[0x18 // 4]))
    print("基址校验 hp=%d / max=%d\n" % (int(probe[0x18 // 4]), int(probe[0x20 // 4])))

    plan = [("home", None), ("E", 2), ("E", 2), ("W", 6), ("W", 6), ("home2", 2)]

    rows = []
    for tag, idx in plan:
        if idx is not None:
            move(act, idx, args.steps)
        s = grab(rd, sb)
        o = grab(rd, ob)
        rows.append((tag, s, o))
        print("  %-6s self %s" % (tag, " ".join("%s=%9.3f" % (n, s[o2 // 4]) for n, o2 in CAND[:9])))
        print("         opp  %s" % " ".join("%s=%9.3f" % (n, o[o2 // 4]) for n, o2 in CAND[:9]))
        print("         self hp=%d/%d   mirror=%g/%g" % (
            int(s[0x18 // 4]), int(s[0x20 // 4]), s[0x24C // 4], s[0x274 // 4]))

    print("\n=== 汇总：各候选在 6 个采样点上的变化 ===")
    for nm, off in CAND[:9]:
        col = [r[1][off // 4] for r in rows]
        span = max(col) - min(col)
        back = abs(col[-1] - col[0])
        print("  %-6s %s   跨度 %8.3f  回到原点差 %7.3f" % (
            nm, " ".join("%9.3f" % v for v in col), span, back))

    print("\n=== opp 侧 ===")
    for nm, off in CAND[:9]:
        col = [r[2][off // 4] for r in rows]
        span = max(col) - min(col)
        print("  %-6s %s   跨度 %8.3f" % (nm, " ".join("%9.3f" % v for v in col), span))


if __name__ == "__main__":
    main()
