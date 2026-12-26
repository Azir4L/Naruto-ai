#!/usr/bin/env python
"""定位世界坐标 —— 直接看「移动前后到底哪些槽在变」，不做花哨假设。

前几版失败的教训：加上各种判定链后候选全被筛空，说明假设本身就错了
（位置可能不是 fighter table ±N 内的 float，也可能根本不是 float）。

这一版只做一件事：把 arena 段整个读一遍，按住方向走一段，再读一遍，
**把所有变化槽按「变化幅度排序」全列出来**，交给人眼判断哪一对是 (x, y)。

arena 段实测 67~174 MB，单趟 1~2.3 s，正好卡在「状态能保持」的窗口里。

用法：
  py pos_diff.py                     # 只扫 fighter 所在的 arena 段
  py pos_diff.py --dir 0             # 往 N 走
  py pos_diff.py --top 60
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
import arena as AR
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


def seg_of(pid, addr):
    """从 /proc/pid/maps 找 addr 所在的 rw 段。R.su 返回 CompletedProcess。"""
    cp = R.su("cat /proc/%d/maps" % pid)
    text = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(text, bytes):
        text = text.decode(errors="replace")
    best = None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or "r" not in parts[1] or "w" not in parts[1]:
            continue
        rng = parts[0]
        lo_s, hi_s = rng.split("-")
        lo, hi = int(lo_s, 16), int(hi_s, 16)
        if lo <= addr < hi:
            best = (lo, hi - lo, parts[-1] if len(parts) > 5 else "[anon]")
    return best


def read_seg(rd, lo, ln, chunk_mb=32):
    CH = chunk_mb * 1024 * 1024
    buf = np.full(ln // 4, np.nan, dtype=np.float64)
    for off in range(0, ln, CH):
        n = min(CH, ln - off)
        n24 = n // 4 * 4
        try:
            res = rd.read_block(lo + off, n24, chunk=256 * 1024)
        except Exception:
            continue
        # read_block 返回 (bytes, bad_chunks)
        raw = res[0] if isinstance(res, tuple) else res
        if not raw:
            continue
        a = np.frombuffer(raw[:n24], dtype="<f4").astype(np.float64)
        buf[off // 4: off // 4 + len(a)] = a
    return buf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=int, default=2)
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--min", type=float, default=0.5, help="最小变化量")
    ap.add_argument("--seg", action="store_true", help="只扫 arena 段（默认）")
    args = ap.parse_args()

    rd, pid = reader()
    rec = S.load()
    sb = _addr(rec["self_cur"]) - 0x18
    seg = seg_of(pid, sb)
    if not seg:
        raise SystemExit("找不到 arena 段")
    lo, ln, name = seg
    print("pid %d  arena 段 %#x-%#x  %.1f MB  %s" % (pid, lo, lo + ln, ln / 1048576, name))

    act = ActClient()
    R.tap(*AR.HUD_RESET if hasattr(AR, "HUD_RESET") else (1024, 88))
    time.sleep(1.3)

    t = time.time()
    A = read_seg(rd, lo, ln)
    print("A 段快照 %.2fs" % (time.time() - t))

    act.send("act1 %d" % args.dir)
    time.sleep(0.70)
    act.send("act1 8")
    time.sleep(0.32)

    t = time.time()
    B = read_seg(rd, lo, ln)
    print("B 段快照 %.2fs" % (time.time() - t))

    d = np.abs(B - A)
    ok = np.isfinite(A) & np.isfinite(B)
    d = np.where(ok, d, 0.0)
    idx = np.where(d > args.min)[0]
    print("\n变化槽 >%.2f 的: %d 个（占 %.3f%%）" % (args.min, len(idx), len(idx) / len(A) * 100))

    order = idx[np.argsort(-d[idx])]
    print("\n=== 按变化量降序前 %d ===" % args.top)
    for i in order[:args.top]:
        addr = lo + i * 4
        print("  %#x  (arena%+#010x)  A=%14.4f  B=%14.4f  Δ=%12.4f" % (addr, i * 4, A[i], B[i], d[i]))

    # 找相邻成对（Δ 都在 4~32 字节内，且都变化明显）—— 位置 (x,y) 就是这样
    print("\n=== 相邻成对候选（Δoffset ≤ 32，两者都变化）===")
    s = set(int(i) for i in idx)
    seen = set()
    for i in order[:400]:
        for step in (4, 8, 12, 16, 20, 24, 28, 32):
            j = int(i) + step // 4
            if j in s and (int(i), j) not in seen:
                seen.add((int(i), j))
                print("  arena%+#010x / %+#010x  Δ=%2d  A=(%12.3f, %12.3f) B=(%12.3f, %12.3f)"
                      % (int(i) * 4, j * 4, step, A[i], A[j], B[i], B[j]))
                break


if __name__ == "__main__":
    main()
