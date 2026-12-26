# -*- coding: utf-8 -*-
"""KHTransform 结构指纹扫描 v2（完全不用类名、不用 nrtclass --class）。

依据实测字节布局（每个分量 = 8 字节 Q32.32 值 + 8 字节 flag，stride 16）：
    对象 +0x20/+0x30/+0x40 = 三元组 A
    对象 +0x50/+0x60/+0x70 = 三元组 B
    对象 +0x80/+0x90/+0xA0 = 三元组 C
    A == B == C == (x, 0, z)，flag 全 1，|x|<=14、|z|<=14、x 非零

（b48 实测 dump：+0x40=-0.97 +0x50=-2.958 +0x60=0.0 +0x70=-0.97 +0x80=-2.958
  +0x90=0.0 +0xA0=-0.97；b59 实测 _pos 读 +0x80 得 (7.57, 0, -0.755)。）

用法：
    py -u tf_scan2.py              # 扫全部 rw 匿名段
    py -u tf_scan2.py 700          # 只扫前 700 MB（大段优先）
"""
import os
import re
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mem_dd as MD

Q = 4294967296.0
VMAX = int(40.0 * Q)
XZMAX = int(14.0 * Q)
VMIN = int(0.05 * Q)
W = 24          # 需要一个对象覆盖 0..0xA8 → 至少 22 个 int64


def parse_maps(pid):
    txt = MD.sh_text("cat /proc/%d/maps" % pid, to=90)
    segs = []
    for ln in txt.splitlines():
        m = re.match(r"^([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s*(.*)$", ln)
        if not m:
            continue
        lo, hi = int(m.group(1), 16), int(m.group(2), 16)
        perm, nm = m.group(3), m.group(4).strip()
        if not perm.startswith("rw") or nm.startswith("["):
            continue
        if hi - lo < 4096:
            continue
        segs.append((lo, hi))
    segs.sort()
    return segs


def read_chunk(pid, addr, ln, step=16 * 1048576):
    """分块读；任一子块失败就返回已经读到的部分（None 表示一块都没读到）。

    实测：某些 rw 段（尤其 PROT_NONE 保护位被改过的）dd 会直接空输出，
    不能让这种情况中断整轮扫描 —— 只要 alive 就继续下一段。
    """
    buf = bytearray()
    off = 0
    while off < ln:
        n = min(step, ln - off)
        b = MD.read(pid, addr + off, n, gap=0.0, retry=0)
        if b is None:
            break
        buf += b
        if len(b) < n:
            break
        off += n
    return bytes(buf) if buf else None


def scan_block(pid, lo, ln, want=200):
    b = read_chunk(pid, lo, ln)
    if b is None:
        return None
    n = len(b) // 8
    if n < W + 8:
        return []
    A = np.frombuffer(b[:n * 8], dtype="<q")
    m = n - W
    FL = [5, 7, 9, 11, 13, 15, 17, 19, 21]
    VV = [4, 6, 8, 10, 12, 14, 16, 18, 20]
    ok = np.ones(m, dtype=bool)
    for o in FL:
        ok &= A[o:o + m] == 1
    for o in VV:
        ok &= np.abs(A[o:o + m]) < VMAX
    ok &= A[6:6 + m] == 0          # y 分量 == 0
    ok &= A[12:12 + m] == 0
    ok &= A[18:18 + m] == 0
    ok &= A[4:4 + m] == A[10:10 + m]
    ok &= A[10:10 + m] == A[16:16 + m]
    ok &= A[8:8 + m] == A[14:14 + m]
    ok &= A[14:14 + m] == A[20:20 + m]
    ok2 = np.abs(A[16:16 + m]) > VMIN
    ok &= ok2
    idx = np.nonzero(ok)[0]
    out = []
    for i in idx[:want]:
        base = lo + 8 * int(i)
        x = A[int(i) + 16] / Q
        z = A[int(i) + 20] / Q
        if abs(x) > 14.0 or abs(z) > 14.0:
            continue
        out.append((base, (round(float(x), 4), 0.0, round(float(z), 4))))
    return out


def main():
    cap_mb = float(sys.argv[1]) if len(sys.argv) > 1 else 1e9
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    segs = parse_maps(pid)
    tot = sum(h - l for l, h in segs) / 1048576.0
    print("[s] pid %d  rw 匿名段 %d / %.0f MB" % (pid, len(segs), tot))

    segs.sort(key=lambda s: -(s[1] - s[0]))
    budget = cap_mb * 1048576.0
    plan, used = [], 0.0
    for lo, hi in segs:
        ln = (hi - lo) & ~7
        if used + ln > budget:
            continue
        plan.append((lo, ln))
        used += ln
    print("[s] 计划 %d 段 / %.0f MB" % (len(plan), used / 1048576.0))

    hits = []
    t0 = time.time()
    for k, (lo, ln) in enumerate(plan):
        r = scan_block(pid, lo, ln)
        if r is None:
            print("[s] 段 %#x (%d MB) 读不到，跳过" % (lo, ln // 1048576))
            if not MD.alive(pid):
                print("!! 进程已死")
                break
            continue
        if r:
            hits += r
            print("[s] %#x-%#x %4d MB → %d（累计 %d）"
                  % (lo, lo + ln, ln // 1048576, len(r), len(hits)))
            for base, p in r[:8]:
                print("      %#-14x %s" % (base, p))
        if k % 10 == 9 and not MD.alive(pid):
            print("!! 进程在扫第 %d 段后死亡" % k)
            break
    print("[s] 完成 %.1fs 命中 %d alive=%s" % (time.time() - t0, len(hits), MD.alive(pid)))
    if hits:
        import json
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "models", "tf_hits.json")
        with open(os.path.abspath(p), "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "ts": time.time(),
                       "hits": [[("%#x" % b), list(x)] for b, x in hits]}, f, indent=1)
        print("[s] 写入 models/tf_hits.json（%d 条）" % len(hits))
    return 0


if __name__ == "__main__":
    sys.exit(main())
