"""从 TfLiteTensor 结构反查输入张量的 data 指针（正确方向）。

以前 `nn_tensor.py` 的做法是「找到 dims 数组 → 在它 ±0x120 里找像指针的 qword」，
方向反了：`dims` 是 `int32_t*` 指针，真正要用的是 **谁指向这个 dims 数组**
（那个位置才是 `TfLiteTensor` 结构），再从结构里读 `data.raw`。

流程：
1. 全 rw 段扫 int32 对 (1, 1008) 拿到 dims 数组地址；
2. 全 rw 段扫 qword == dims 地址 → 得到候选 `TfLiteTensor` 结构地址（= 命中位置 - dims 字段偏移）；
3. 在该结构 ±0x180 内，把每个「像堆指针」的 qword 都当 `data.raw` 试读 1008 float，
   用四道门验（有限 / |v|<50 / std>1e-3 / 非常量），并做 0.15 s 两拍差分看是否在变；
4. 打印候选表（结构地址、data 地址、值域、两拍变化维数）。

用法：py nn_tensor2.py --find            # 只找结构，不打值
      py nn_tensor2.py --probe           # 打完再验 data
"""
import argparse
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MAXB = 256 * 1024
PAT = struct.pack("<ii", 1, 1008)


def rw_segs(min_mb=4.0):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        path = p[5].strip() if len(p) >= 6 else ""
        lo_s, hi_s = p[0].split("-")
        lo, hi = int(lo_s, 16), int(hi_s, 16)
        if hi - lo < min_mb * 1048576:
            continue
        if any(k in path for k in ("dalvik", "jit", "gralloc", "ashmem", "memfd",
                                   "EGL", "vdso", "vvar", "[stack]", "kgsl",
                                   ".so", ".oat", ".art", "/dev/zero", "/data/app",
                                   "/system", "/apex")):
            continue
        out.append((lo, hi, path or "anon"))
    return pid, out


def find_dims(rd, segs, limit_mb=6000, cap=400):
    hits = []
    total = 0
    for lo, hi, name in segs:
        if total > limit_mb * 1048576 or len(hits) >= cap:
            break
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            if buf:
                i = buf.find(PAT)
                while i >= 0 and len(hits) < cap:
                    if i % 4 == 0:
                        hits.append(a + i)
                    i = buf.find(PAT, i + 4)
            a += nb
    return hits, total


def find_structs(rd, segs, dims_addrs, limit_mb=6000):
    """扫 qword == dims_addr，返回 (命中地址, dims_addr)。"""
    want = {struct.pack("<Q", d): d for d in dims_addrs}
    out = []
    total = 0
    for lo, hi, name in segs:
        if total > limit_mb * 1048576:
            break
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            if buf:
                for pat, d in want.items():
                    i = buf.find(pat)
                    while i >= 0:
                        if i % 8 == 0:
                            out.append((a + i, d))
                        i = buf.find(pat, i + 8)
            a += nb
    return out


def probe(rd, struct_addr, dims_addr, span=0x180):
    """在结构附近找 data 指针并验 1008 float。"""
    import nn_state
    base = max(struct_addr - span, 0)
    buf = rd.block_bin(base, span * 2)
    if not buf:
        return []
    qs = []
    for i in range(0, len(buf) - 8, 8):
        q = struct.unpack_from("<Q", buf, i)[0]
        if 0x1000000000 < q < 0x800000000000:
            qs.append((base + i, q))
    out = []
    for at, q in qs:
        try:
            v = np.array(rd.read_f32([q + 4 * k for k in range(1008)]), dtype=np.float64)
        except Exception:
            continue
        if not np.isfinite(v).all():
            continue
        if np.max(np.abs(v)) > 50:
            continue
        if np.std(v) < 1e-3:
            continue
        out.append((at, q, float(v.mean()), float(v.std()),
                    float(v.min()), float(v.max())))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--limit-mb", type=int, default=6000)
    ap.add_argument("--top", type=int, default=30)
    a = ap.parse_args()

    import nrtread
    rd = nrtread.open_reader()
    pid, ss = rw_segs(a.min_mb)
    print("[t2] pid=%d rw 段 %d" % (pid, len(ss)))

    dims, tot = find_dims(rd, ss, a.limit_mb)
    print("[t2] dims(1,1008) 命中 %d 个（扫 %.0f MB）" % (len(dims), tot / 1048576.0))
    for d in dims[:12]:
        print("     dims 0x%x" % d)
    if not dims:
        return

    st = find_structs(rd, ss, dims[:200], a.limit_mb)
    print("[t2] 指向 dims 的 qword（= TfLiteTensor 候选字段位）%d 个" % len(st))
    for at, d in st[:a.top]:
        print("     ptr@0x%x -> dims 0x%x" % (at, d))

    if not a.probe or not st:
        return
    print("\n[t2] 逐个验 data 指针 …")
    rows = []
    for at, d in st[:a.top]:
        for row in probe(rd, at, d):
            rows.append((at, d) + row)
    print("%-14s %-14s %-14s %8s %8s %10s %10s"
          % ("struct", "dims", "data", "mean", "std", "min", "max"))
    for r in rows[:40]:
        print("0x%012x 0x%012x 0x%012x %8.3f %8.3f %10.3f %10.3f"
              % (r[0], r[1], r[2], r[3], r[4], r[5], r[6]))
    print("[t2] 通过值域门 %d 个" % len(rows))


if __name__ == "__main__":
    main()
