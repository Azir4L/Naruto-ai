# -*- coding: utf-8 -*-
"""actor → transform 批量定位（不要逐指针单读）。

上一版对 260 个 actor × 0xC00 字节里每个 8 字节字都去 `MD.read(ptr,8)`
（约 26 万次 adb 调用）→ 跑了 20 分钟没结束。本版改为：
  1) 先把 260 个 actor 的 0xC00 字节一次读进来（260 次 adb）
  2) 收集所有候选指针值（在 0x10000 .. 1<<46 之间）
  3) 把候选指针按 4 MB 窗口聚簇，每簇一次 `MD.read(lo, 4MB)` 读回
  4) 在内存里判断 cluster 里的每个候选位置的头 8 字节是否 == KHTransform klass
  → adb 调用从 26 万降到 ~300 次

用法: py -u _diag_actor3.py
"""
import os
import re
import subprocess
import sys
import time

import numpy as np

import mem_dd as MD
import transform as T

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
Q = 4294967296.0
ARENA = 14.0
WIN = 4 << 20


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


def load_objs(name):
    p = os.path.join(CAP, name)
    txt = open(p, "r", encoding="utf-8", errors="replace").read()
    return [int(m.group(1), 16) for m in re.finditer(r"obj=(0x[0-9a-fA-F]+)", txt)]


def read_np(pid, addr, ln):
    """读 [addr, addr+ln) 并返回 np.uint64 视图（只读 ln//8*8 字节）。"""
    b = MD.read(pid, addr, ln, gap=0)
    if not b:
        return None
    n = len(b) // 8
    if n == 0:
        return None
    return np.frombuffer(b[:n * 8], dtype="<u8")


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    tk = T.klass_safe("KHTransform")
    actors = load_objs("act_objs.txt")
    print("[a3] pid=%d tf_klass=%#x actors=%d" % (pid, tk, len(actors)), flush=True)

    SPAN = 0xC00
    t0 = time.time()
    ptrs = []           # (ptr_value, actor, off)
    for i, a in enumerate(actors):
        u = read_np(pid, a, SPAN)
        if u is None or len(u) < 8:
            continue
        vals = u
        sel = np.nonzero((vals >= 0x10000) & (vals < (1 << 46)))[0]
        for j in sel:
            ptrs.append((int(vals[j]), a, int(j) * 8))
        if (i + 1) % 50 == 0:
            print("[a3] actor %d/%d  候选指针 %d  %.0fs"
                  % (i + 1, len(actors), len(ptrs), time.time() - t0), flush=True)
    print("[a3] 候选指针 %d 个（%.0fs）" % (len(ptrs), time.time() - t0), flush=True)

    # 按 4MB 窗口聚簇
    ptrs.sort()
    clusters = []
    cur = []
    cur_hi = -1
    for p in ptrs:
        v = p[0]
        if not cur:
            cur = [p]
            cur_hi = v
            continue
        if v - cur_hi <= WIN:
            cur.append(p)
            cur_hi = v
        else:
            clusters.append(cur)
            cur = [p]
            cur_hi = v
    if cur:
        clusters.append(cur)
    print("[a3] 聚成 %d 簇" % len(clusters), flush=True)

    hits = {}
    for ci, cl in enumerate(clusters):
        lo = cl[0][0]
        hi = cl[-1][0] + 8
        hi = min(hi, lo + (32 << 20))       # 单簇上限 32 MB
        u = read_np(pid, lo, hi - lo)
        if u is None:
            continue
        for v, a, off in cl:
            k = (v - lo) // 8
            if 0 <= k < len(u) and int(u[k]) == tk:
                hits.setdefault(v, []).append((a, off))
        if (ci + 1) % 40 == 0:
            print("[a3] 簇 %d/%d  命中 tf %d  %.0fs"
                  % (ci + 1, len(clusters), len(hits), time.time() - t0), flush=True)

    print("[a3] 命中 KHTransform 的不同地址 %d 个（%.0fs）"
          % (len(hits), time.time() - t0), flush=True)

    offs = {}
    for v, lst in hits.items():
        for a, off in lst:
            offs.setdefault(off, []).append((a, v))
    for off in sorted(offs):
        lst = offs[off]
        print("   off=%#05x  n=%d  例 actor=%#x tf=%#x"
              % (off, len(lst), lst[0][0], lst[0][1]), flush=True)

    print("[a3] 逐个 transform 的坐标：", flush=True)
    good = []
    for v in sorted(hits):
        b = MD.read(pid, v, 0xB0, gap=0)
        if not b or len(b) < 0xB0:
            continue
        head = int.from_bytes(b[:8], "little")
        def comp(o):
            val = int.from_bytes(b[o:o + 8], "little", signed=True)
            fl = int.from_bytes(b[o + 8:o + 16], "little")
            return val / Q, fl
        x, fx = comp(0x80)
        y, fy = comp(0x90)
        z, fz = comp(0xA0)
        ok = (head == tk and (fx, fy, fz) == (1, 1, 1) and abs(y) < 0.05
              and abs(x) < ARENA and abs(z) < ARENA
              and not (abs(x) < 0.01 and abs(z) < 0.01))
        print("   %s tf=%#x (%.3f,%.3f,%.3f) actor=%#x"
              % ("OK " if ok else "   ", v, x, y, z, hits[v][0][0]), flush=True)
        if ok:
            good.append((v, x, z))
    print("[a3] 结构合格 %d 个: %s"
          % (len(good), [("%#x" % v, round(x, 2), round(z, 2)) for v, x, z in good]),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
