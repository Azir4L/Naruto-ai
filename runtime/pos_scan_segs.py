#!/usr/bin/env python
"""逐段扫描 rw 内存找「世界坐标」，判据是双向回摆。

为什么用这个判据（血的教训）：
  - 单次差分（home→E）会命中大量「每帧递增的计时器」（实测 arena 段里那个
    5245.22 → 5246.26 就是，E 和 W 都涨）。
  - 真正的坐标必须满足：往 E 走变大、往 W 走变小、回到原点附近。

判据（每个槽独立判定）：
    |vE - vH| > TH  且  |vW - vH| > TH
    sign(vE - vH) != sign(vW - vH)          ← 反向
    0.2 < |vE-vH| / |vW-vH| < 5             ← 幅度相当（不是噪声抖动）
    |vH| < 20000                            ← 合理量级
  float32 与 float64 两种宽度都扫（这个游戏 Lua 侧是 double）。

用法：
    py pos_scan_segs.py --min-mb 40 --each 2       # 从大到小，每段最多扫 2 次? 不，每段 3 快照
    py pos_scan_segs.py --only 0x12c00000          # 只扫某一段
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
TH = 0.5


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先跑 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def rw_segs(pid):
    cp = R.su("cat /proc/%d/maps" % pid)
    txt = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(txt, bytes):
        txt = txt.decode(errors="replace")
    rows = []
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        rows.append((lo, hi - lo, p[-1] if len(p) > 5 else "[anon]"))
    rows.sort(key=lambda r: -r[1])
    return rows


def read_raw(rd, lo, ln):
    buf = bytearray()
    CH = CHUNK_MB * 1024 * 1024
    for off in range(0, ln, CH):
        n = min(CH, ln - off)
        try:
            res = rd.read_block(lo + off, n, chunk=256 * 1024)
        except Exception:
            buf.extend(b"\x00" * n)
            continue
        raw = res[0] if isinstance(res, tuple) else res
        if not raw:
            buf.extend(b"\x00" * n)
        else:
            buf.extend(raw)
            if len(raw) < n:
                buf.extend(b"\x00" * (n - len(raw)))
    return np.frombuffer(bytes(buf), dtype=np.uint8)


def as_f32(b):
    n = len(b) // 4 * 4
    return np.frombuffer(b[:n], dtype="<f4").astype(np.float64)


def as_f64(b):
    n = len(b) // 8 * 8
    return np.frombuffer(b[:n], dtype="<f8")


def judge(vH, vE, vW, scale):
    ok = np.isfinite(vH) & np.isfinite(vE) & np.isfinite(vW)
    dE = np.where(ok, vE - vH, 0.0)
    dW = np.where(ok, vW - vH, 0.0)
    near = ok & (np.abs(vH) < 20000)
    m = (near
         & (np.abs(dE) > TH) & (np.abs(dW) > TH)
         & (np.sign(dE) != np.sign(dW))
         & (np.abs(dE) / np.maximum(np.abs(dW), 1e-9) > 0.2)
         & (np.abs(dE) / np.maximum(np.abs(dW), 1e-9) < 5.0))
    return np.where(m)[0], dE, dW


def move(act, idx, secs):
    act.send("act1 %d" % idx)
    time.sleep(secs)
    act.send("act1 8")
    time.sleep(0.30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mb", type=float, default=40.0)
    ap.add_argument("--only", default="")
    ap.add_argument("--steps", type=float, default=0.80)
    args = ap.parse_args()

    rd, pid = reader()
    segs = rw_segs(pid)
    print("pid %d  rw %d 段 / %.1f MB\n" % (pid, len(segs), sum(s[1] for s in segs) / 1048576))

    if args.only:
        segs = [s for s in segs if int(args.only, 16) == s[0]]
    else:
        segs = [s for s in segs if s[1] / 1048576 >= args.min_mb]

    act = ActClient()
    R.tap(1024, 88)
    time.sleep(1.5)

    total_hits = 0
    for k, (lo, ln, nm) in enumerate(segs):
        mb = ln / 1048576
        print("[%d/%d] %#x  %.1f MB  %s" % (k + 1, len(segs), lo, mb, nm))
        t = time.time()
        B0 = read_raw(rd, lo, ln)
        t0 = time.time() - t
        move(act, 2, args.steps)
        t = time.time()
        B1 = read_raw(rd, lo, ln)
        t1 = time.time() - t
        move(act, 6, args.steps)
        t = time.time()
        B2 = read_raw(rd, lo, ln)
        t2 = time.time() - t
        print("      读 3 趟 %.1f/%.1f/%.1fs" % (t0, t1, t2))

        found = []
        for tag, conv, width in (("f32", as_f32, 4), ("f64", as_f64, 8)):
            n = min(len(B0), len(B1), len(B2))
            idx, dE, dW = judge(conv(B0[:n]), conv(B1[:n]), conv(B2[:n]), width)
            # 至少 2 个槽相邻（坐标成对出现）
            if len(idx):
                pair = 0
                s = set(idx.tolist())
                for i in idx:
                    if (i + width // 4) in s or (i - width // 4) in s:
                        pair += 1
                print("      [%s] 候选 %d 个，成对 %d" % (tag, len(idx), pair))
                for i in idx[:12]:
                    a = conv(B0[:n])[i]
                    print("         %#x  H=%12.4f  E=%+9.3f  W=%+9.3f"
                          % (lo + i * width, a, dE[i], dW[i]))
                found.append((tag, len(idx), pair))
                total_hits += len(idx)
        if not found:
            print("      -- 无候选 --")
        print()

    print("总计候选 %d 个" % total_hits)


if __name__ == "__main__":
    main()
