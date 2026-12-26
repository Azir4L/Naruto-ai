# -*- coding: utf-8 -*-
"""不用类名、不用 nrtclass 的「结构指纹」扫描：直接在内存里找 KHTransform。

依据实测布局（Q32.32 + stride 16：每个分量 8 字节值 + 8 字节 flag=1）：
    +0x20 / +0x50 / +0x60 / +0x70 / +0x80 / +0x90 / +0xA0  都是合法坐标槽
    且 (+0x50) 的三元组 == (+0x80) 的三元组（同一位置的多份副本）
    活动实例的 +0x80 是 (x, 0, z)，|x|<14、|z|<14

这条判据完全绕过 `nrtclass --class`（会杀进程）与类名（pid 变了就失配），
只用 dd 顺序读内存 + numpy 位运算，实测 25 次打开 / 800 MB 不触发 TP。

用法：
    py -u tf_scan.py            # 扫默认预算
    py -u tf_scan.py 800 32     # cap_mb=800 chunk_mb=32
"""
import os
import re
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mem_dd as MD

Q = 4294967296.0
MAXV = int(40.0 * Q)          # |值| 上限（Q32.32）
OFF = [0x04, 0x0A, 0x0C, 0x0E, 0x10, 0x12, 0x14]   # 0x20/8 ... 0xA0/8（int64 索引）


def parse_maps(pid):
    txt = MD.sh_text("cat /proc/%d/maps" % pid, to=90)
    out = []
    for ln in txt.splitlines():
        m = re.match(r"^([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s*(.*)$", ln)
        if not m:
            continue
        lo, hi = int(m.group(1), 16), int(m.group(2), 16)
        perm, nm = m.group(3), m.group(4).strip()
        if not perm.startswith("rw") or nm.startswith("["):
            continue
        out.append((lo, hi))
    out.sort()
    return out


def read_chunk(pid, addr, ln, chunk_mb=32):
    """按 chunk_mb 分块 dd 读，返回合并后的 bytes（失败返回 None）。"""
    step = int(chunk_mb * 1048576)
    buf = bytearray()
    off = 0
    while off < ln:
        n = min(step, ln - off)
        b = MD.read(pid, addr + off, n, gap=0.0)
        if b is None:
            return None
        buf += b
        if len(b) < n:
            break
        off += n
    return bytes(buf)


def scan_block(pid, lo, ln, chunk_mb=32, want=64):
    """在一段里找符合条件的对象基址。"""
    b = read_chunk(pid, lo, ln, chunk_mb)
    if b is None:
        return None
    n = len(b) // 8
    A = np.frombuffer(b[:n * 8], dtype="<q")
    C = (A[1:n - 1] == 1) & (np.abs(A[0:n - 2]) < MAXV)   # C[i] = 槽 i 合法
    # 需要 C 长度对齐，重新构造：C 表示 int64 索引 i 是一个合法坐标值
    C = np.zeros(n, dtype=bool)
    C[:-1] = (A[1:] == 1) & (np.abs(A[:-1]) < MAXV)
    m = n - 24
    if m <= 0:
        return []
    ok = np.ones(m, dtype=bool)
    for o in OFF:
        ok &= C[o:o + m]
    idx = np.nonzero(ok)[0]
    out = []
    for i in idx[:want]:
        base = lo + 8 * int(i)
        x1, y1, z1 = [A[int(i) + o] / Q for o in (0x0A, 0x0C, 0x0E)]
        x2, y2, z2 = [A[int(i) + o] / Q for o in (0x10, 0x12, 0x14)]
        if abs(x1 - x2) > 1e-6 or abs(z1 - z2) > 1e-6:
            continue
        if abs(x2) > 14.0 or abs(z2) > 14.0:
            continue
        out.append((base, (round(x2, 4), round(y2, 4), round(z2, 4))))
    return out


def main():
    cap_mb = float(sys.argv[1]) if len(sys.argv) > 1 else 800.0
    chunk_mb = float(sys.argv[2]) if len(sys.argv) > 2 else 32.0
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    segs = parse_maps(pid)
    tot_mb = sum(h - l for l, h in segs) / 1048576.0
    print("[t] pid %d  rw 匿名段 %d 个 / %.0f MB  cap=%.0f MB chunk=%.0f MB"
          % (pid, len(segs), tot_mb, cap_mb, chunk_mb))

    # 只扫「大段」（真对象都在堆里），按大小降序，凑到 cap
    segs.sort(key=lambda s: -(s[1] - s[0]))
    budget = cap_mb * 1048576.0
    used = 0.0
    plan = []
    for lo, hi in segs:
        ln = (hi - lo) & ~7
        if ln < 65536:
            continue
        if used + ln > budget:
            continue
        plan.append((lo, ln))
        used += ln
    print("[t] 计划扫 %d 段 / %.0f MB" % (len(plan), used / 1048576.0))

    hits = []
    t0 = time.time()
    for k, (lo, ln) in enumerate(plan):
        r = scan_block(pid, lo, ln, chunk_mb=chunk_mb)
        if r is None:
            print("[t] 段 %#x 读失败，停（可能进程已死）" % lo)
            break
        if r:
            hits += r
            print("[t] 段 %#x-%#x(%d MB) 命中 %d 累计 %d"
                  % (lo, lo + ln, ln // 1048576, len(r), len(hits)))
        if not MD.alive(pid):
            print("!! 进程在扫第 %d 段时死亡" % k)
            break
    print("[t] 完成 %.1f s  命中 %d   alive=%s"
          % (time.time() - t0, len(hits), MD.alive(pid)))
    for base, p in hits[:60]:
        print("   %#-14x %s" % (base, p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
