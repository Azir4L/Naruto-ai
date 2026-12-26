# -*- coding: utf-8 -*-
"""vt_scan.py —— 按 vtable 指针找 libLocalAIService 的 C++ 对象。

思路（这条之前从没试过）：
    `libLocalAIService.so` 导出 `Local_AI_Service_Inference` 等 C 函数，
    但内部是 C++：`avatarai::{Episode, RunPipeline, ModelPredictor, StateBuilder,
    PostAction_EngineCpp/Lua}`。C++ 对象第一个 8 字节就是 **vtable 指针**，
    而 vtable 本身在模块的 `.data.rel.ro` 里 —— 也就是落在
    `libLocalAIService.so` 已映射的地址区间内。

    所以：扫全进程 rw 匿名段，找「值落在 libLocalAIService 映射区间」的 8 字节数
    → 每个命中就是一个 `this` 指针 → 顺着它读对象内容，
    看能不能在里面找到 1008/1028 维 float 数组、或 int64 的满血常数 3105960。

为什么值得试：
    - 不需要 hook、不需要 ptrace、不需要寄存器（uprobe 的 fetcharg 这台内核不支持）。
    - 之前所有「按值搜」都死在「同值的副本太多」；vtable 是**结构**判据，
      召回率天然低。而 `libtersafe`/`libRoosterNN` 的 vtable 区间不同，可以排除。
"""

import argparse
import struct

import nrtread as NR
import relaunch as R

PAGE = 4096
HP_FULL = 3105960


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def maps_of(pid):
    raw = su("cat /proc/%d/maps" % pid)
    rows = []
    for line in raw.splitlines():
        q = line.split()
        if len(q) < 5:
            continue
        try:
            lo, hi = [int(x, 16) for x in q[0].split("-")]
        except ValueError:
            continue
        rows.append((lo, hi, q[1], q[4] if len(q) >= 6 else ""))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-hits", type=int, default=400)
    ap.add_argument("--probe", type=int, default=0x40,
                    help="每个命中读多少字节做内容体检")
    a = ap.parse_args()

    pid = int(R.pid())
    print("[vt] pid = %d" % pid)
    rows = maps_of(pid)

    # 1) libLocalAIService 的映射区间（vtable 只在 r--/r-x 段里）
    code = [(lo, hi) for lo, hi, perm, name in rows
            if "LocalAIService" in name and ("r--" in perm or "r-x" in perm)]
    if not code:
        print("[vt] 找不到 libLocalAIService 映射")
        return
    c_lo = min(x[0] for x in code)
    c_hi = max(x[1] for x in code)
    print("[vt] libLocalAIService 代码/只读区间 = 0x%x-0x%x（%d 段）"
          % (c_lo, c_hi, len(code)))
    for lo, hi in code:
        print("      0x%x-0x%x  %.1f MB" % (lo, hi, (hi - lo) / 1048576.0))

    # 2) 待扫的 rw 匿名段
    segs = [(lo, hi) for lo, hi, perm, name in rows
            if "rw" in perm and (hi - lo) >= a.min_mb * 1048576
            and (not name or name.startswith("[")) and "kgsl" not in name]
    segs.sort(key=lambda t: -(t[1] - t[0]))
    total_mb = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[vt] 待扫 rw 段 %d 个 / %.0f MB" % (len(segs), total_mb))

    rd = NR.Reader()          # 构造即建连，没有 open()
    hits = []
    CH = 4 * 1024 * 1024
    for lo, hi in segs:
        cur = lo
        while cur < hi and len(hits) < a.max_hits:
            n = min(CH, hi - cur)
            try:
                buf = rd.block(cur, n)
            except Exception as e:
                if "unreadable" in str(e):
                    cur += n
                    continue
                raise
            mv = memoryview(buf)
            for off in range(0, len(buf) - 8, 8):
                v = struct.unpack_from("<Q", mv, off)[0]
                if c_lo <= v < c_hi:
                    hits.append((cur + off, v))
                    if len(hits) >= a.max_hits:
                        break
            cur += n
    rd.close()

    print("[vt] 命中 %d 个 vtable 指针" % len(hits))
    for addr, v in hits[:60]:
        print("  obj 0x%-14x -> vt 0x%x (off +0x%x)" % (addr, v, v - c_lo))

    # 3) 内容体检：对象里有没有满血常数 / 长度像 1008 的 float 块
    if hits:
        rd = NR.Reader()      # 构造即建连
        print("\n[vt] 内容体检（前 0x%x 字节）" % a.probe)
        good = []
        for addr, v in hits[:a.max_hits]:
            try:
                b = rd.block(addr, a.probe)
            except Exception:
                continue
            s = bytes(b)
            has_hp = struct.pack("<q", HP_FULL) in s or struct.pack("<i", HP_FULL) in s
            nz = sum(1 for x in s[8:] if x)
            if has_hp or nz > a.probe // 3:
                good.append((addr, v, has_hp, nz))
        for addr, v, has_hp, nz in good[:40]:
            print("  0x%-14x vt 0x%x  hp常数=%-5s 非零字节 %d/%d"
                  % (addr, v, has_hp, nz, a.probe - 8))
        print("[vt] 有内容的 %d 个" % len(good))
        rd.close()


if __name__ == "__main__":
    main()
