#!/usr/bin/env python
"""验证「5245.xx 是相机 X」假设，并沿相机结构找跟随目标（=我的 Transform）。

观察（上一轮 pos_diff）：
  移动一步后唯一变化的 float 是 5245.2227 -> 5246.2690，且其邻域是
    +0x10 = -568.88892   (= -2560/4.5)
    +0x14 = -320.00000   (= -1440/4.5)
    +0x18 = +568.88892
    +0x1c = +320.00000
  这正好是正交相机的「左/下/右/上」半边界。所以 5245.xx 很可能是相机中心 X，
  而相机通常跟随角色 → 可反推位置。

本脚本做两件事：
  1. 方向性测试：E → W → E，看这些槽是否来回摆动（相机跟随会摆，计时器不会）
  2. 结构挖掘：在相机结构 ±0x300 里找 u64 指针，逐个解引用，找
     - 四元数（||q|| ≈ 1）
     - Vector3 三元组（相邻 float 都有限且量级合理）
     - 或者直接找「和相机 X 相近的 float」

用法：py pos_cam.py
"""
import os
import sys
import time
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
from nrtnet import ActClient

CAM = [0x7da722d01334, 0x7da722d014f4, 0x7da722d01bf4, 0x7da722d01a34, 0x7da722e34f74]
PTR_LO = 0x7da600000000
PTR_HI = 0x7da900000000


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def f32(rd, addr):
    raw = rd.read_block(addr, 4)
    raw = raw[0] if isinstance(raw, tuple) else raw
    return struct.unpack("<f", raw)[0] if raw and len(raw) >= 4 else float("nan")


def f32s(rd, addr, n):
    raw = rd.read_block(addr, n * 4)
    raw = raw[0] if isinstance(raw, tuple) else raw
    return np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4").astype(np.float64)


def walk(act, idx, secs=0.7):
    act.send("act1 %d" % idx)
    time.sleep(secs)
    act.send("act1 8")
    time.sleep(0.35)


def main():
    rd, pid = reader()
    act = ActClient()
    print("pid %d\n" % pid)

    R.tap(1024, 88)
    time.sleep(1.4)

    # ---------- 1. 方向性测试 ----------
    print("=== 方向性测试（E → W → E → W）===")
    seq = []
    for tag, idx in (("home", None), ("E", 2), ("W", 6), ("E", 2), ("W", 6)):
        if idx is not None:
            walk(act, idx)
        vals = [round(f32(rd, a), 3) for a in CAM]
        seq.append((tag, vals))
        print("  %-5s %s" % (tag, vals))

    spans = []
    for k in range(len(CAM)):
        col = [s[1][k] for s in seq]
        spans.append((CAM[k], max(col) - min(col), col))
    print("\n  各地址在 4 次移动中的波动范围：")
    for a, sp, col in spans:
        print("    %#x  波动 %.3f   %s" % (a, sp, col))

    # ---------- 2. 结构挖掘 ----------
    base = CAM[1]
    print("\n=== 结构挖掘：%#x ± 0x300 ===" % base)
    lo = base - 0x300
    n = 0x600 // 4
    vals = f32s(rd, lo, n)
    print("  float 视图（非零、非 NaN）：")
    for i, v in enumerate(vals):
        if not np.isfinite(v) or v == 0:
            continue
        off = -0x300 + i * 4
        print("    %+#06x  %16.5f" % (off, v))

    print("\n  u64 指针视图：")
    raw = rd.read_block(lo, 0x600)
    raw = raw[0] if isinstance(raw, tuple) else raw
    ptrs = []
    for o in range(0, len(raw) - 8, 8):
        v = struct.unpack_from("<Q", raw, o)[0]
        if PTR_LO <= v < PTR_HI:
            ptrs.append((-0x300 + o, v))
    print("    找到 %d 个疑似指针" % len(ptrs))
    for off, p in ptrs:
        print("    %+#06x -> %#x" % (off, p))

    # 解引用每个指针，找四元数 / Vector3
    print("\n  解引用（找四元数 ||q||≈1 或 Vector3 三元组）：")
    for off, p in ptrs:
        raw2 = rd.read_block(p, 0x100)
        raw2 = raw2[0] if isinstance(raw2, tuple) else raw2
        if not raw2 or len(raw2) < 32:
            continue
        v2 = np.frombuffer(raw2[:len(raw2) // 4 * 4], dtype="<f4").astype(np.float64)
        hit = []
        for i in range(len(v2) - 3):
            q = v2[i:i + 4]
            if not np.all(np.isfinite(q)) or np.any(np.abs(q) > 2):
                continue
            nq = float(np.dot(q, q))
            if 0.9 < nq < 1.1:
                hit.append(("quat", i * 4, q.tolist()))
        for i in range(len(v2) - 2):
            t = v2[i:i + 3]
            if not np.all(np.isfinite(t)) or np.any(np.abs(t) > 5000) or np.any(np.abs(t) < 1e-6):
                continue
            if t.max() / max(abs(t.min()), 1e-9) > 0 and len(set(np.round(t, 3))) == 3:
                pass
        if hit:
            print("    obj %#x: %d 个四元数候选" % (p, len(hit)))
            for kind, o, q in hit[:4]:
                print("        obj+%#05x %s" % (o, q))


if __name__ == "__main__":
    main()
