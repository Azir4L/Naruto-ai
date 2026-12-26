#!/usr/bin/env python
"""在 arena 段里用「反向回摆」判据找真正的世界坐标。

为什么之前的差分全失败：
  - 只做一次 home→E 差分时，唯一变化的 float 是 5245.22 → 5246.26。
  - 但它做 E→W→E→W 方向性测试时**无论往哪个方向都单调递增**（5398.70 → 5399.93
    → 5401.15 → 5402.39 → 5403.61，每步 +1.23）→ 它是「累计位移量/计时量」，
    不是坐标。

所以判据必须能排除单调量：
    对每个 float32 槽，
      dE = E - home,  dW = W - home
      |dE| > TH 且 |dW| > TH            （两个方向都动）
      且 sign(dE) != sign(dW)            （反向 —— 排除累计量）
      且 0.25 < |dE| / |dW| < 4.0        （幅度相当）
    另外要求第二个 E（E2）与 home 同向且 |E2-home| ≈ |dE|（可重复）。

再对通过的槽看邻居：位置通常成对出现（x 与 y 在 ±4/+8 或 ±16 字节），
也常伴随一段全 0 的 padding（结构体对齐）。

用法：py pos_swing.py [--steps 0.7]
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

CHUNK_MB = 32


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


def arena():
    """返回 (lo, ln) —— fighter table 所在的匿名可写段。"""
    rec = S.load()
    base = _addr(rec["self_cur"]) - 0x18
    pid = S._pid_int()
    cp = R.su("cat /proc/%d/maps" % pid)
    txt = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(txt, bytes):
        txt = txt.decode(errors="replace")
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if lo <= base < hi:
            return lo, hi - lo
    raise SystemExit("找不到 fighter 所在段")


def read_seg(rd, lo, ln):
    buf = np.full(ln // 4, np.nan, dtype=np.float64)
    CH = CHUNK_MB * 1024 * 1024
    for off in range(0, ln, CH):
        n = min(CH, ln - off)
        n24 = n // 4 * 4
        try:
            res = rd.read_block(lo + off, n24, chunk=256 * 1024)
        except Exception:
            continue
        raw = res[0] if isinstance(res, tuple) else res
        if not raw:
            continue
        a = np.frombuffer(raw[:n24], dtype="<f4").astype(np.float64)
        buf[off // 4: off // 4 + len(a)] = a
    return buf


def move(act, idx, secs):
    act.send("act1 %d" % idx)
    time.sleep(secs)
    act.send("act1 8")
    time.sleep(0.35)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=float, default=0.75)
    ap.add_argument("--th", type=float, default=0.4)
    args = ap.parse_args()

    rd, pid = reader()
    lo, ln = arena()
    print("pid %d  arena %#x  %.1f MB  %d 槽\n" % (pid, lo, ln / 1048576, ln // 4))

    act = ActClient()
    R.tap(1024, 88)
    time.sleep(1.5)

    print("[home] 读段 ...")
    A = read_seg(rd, lo, ln)
    move(act, 2, args.steps)
    print("[E]    读段 ...")
    B = read_seg(rd, lo, ln)
    move(act, 6, args.steps)
    print("[W]    读段 ...")
    C = read_seg(rd, lo, ln)
    move(act, 2, args.steps)
    print("[E2]   读段 ...")
    D = read_seg(rd, lo, ln)
    move(act, 6, args.steps)
    print("[W2]   读段 ...")
    E = read_seg(rd, lo, ln)

    ok = np.isfinite(A) & np.isfinite(B) & np.isfinite(C) & np.isfinite(D) & np.isfinite(E)
    dE = np.where(ok, B - A, 0.0)
    dW = np.where(ok, C - A, 0.0)
    dE2 = np.where(ok, D - A, 0.0)
    dW2 = np.where(ok, E - A, 0.0)

    near = np.abs(A) < 20000          # 合理的坐标量级
    m = (ok & near
         & (np.abs(dE) > args.th) & (np.abs(dW) > args.th)
         & (np.sign(dE) != np.sign(dW))
         & (np.abs(dE) / np.maximum(np.abs(dW), 1e-9) > 0.25)
         & (np.abs(dE) / np.maximum(np.abs(dW), 1e-9) < 4.0))
    idx = np.where(m)[0]
    print("\n=== 反向回摆候选（dE 与 dW 反向）: %d 个 ===" % len(idx))

    # 再加一道：第二轮必须同样反向（可重复）
    idx2 = []
    for i in idx:
        e1, w1, e2, w2 = dE[i], dW[i], dE2[i], dW2[i]
        if abs(e2) <= args.th or abs(w2) <= args.th:
            continue
        if np.sign(e2) != np.sign(w2) or np.sign(e2) != np.sign(e1):
            continue
        if abs(e2) / max(abs(e1), 1e-9) < 0.3 or abs(e2) / max(abs(e1), 1e-9) > 3:
            continue
        idx2.append(i)
    print("=== 两轮都可重复: %d 个 ===" % len(idx2))

    def show(i):
        addr = lo + i * 4
        print("  %#x  (arena+%#x)  home=%9.3f  E=%9.3f  W=%9.3f  E2=%9.3f  W2=%9.3f"
              % (addr, addr - lo, A[i], B[i], C[i], D[i], E[i]))
        # 邻居
        nb = []
        for k in range(-6, 7):
            j = i + k
            if 0 <= j < len(A):
                nb.append("%+.3f" % A[j])
        print("      邻域 float32:", " ".join(nb))

    print("\n--- 前 40 个（含邻域）---")
    for i in idx2[:40]:
        show(i)

    if len(idx2) > 40:
        print("\n...(还有 %d 个)" % (len(idx2) - 40))

    np.save(os.path.join(HERE, "..", ".cap", "pos_swing.npy"),
            np.array([A, B, C, D, E], dtype=np.float32))
    print("\n快照已存 .cap/pos_swing.npy  lo=%#x" % lo)


if __name__ == "__main__":
    main()
