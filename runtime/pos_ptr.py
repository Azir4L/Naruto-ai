#!/usr/bin/env python
"""顺着 fighter table 里的指针找 Transform/位置。

之前「±N 字节窗口直接找 float」全失败，说明位置不在 fighter 对象本体的
线性邻域里 —— 它几乎肯定挂在某个子对象（Unity Transform / Lua userdata）上。

做法：
  1. 把 fighter table 前 0x800 当 u64 指针表，挑出像堆指针的（0x7da6_0000_0000 ~ 0x7da8_0000_0000）
  2. 对每个指针解引用 0x200 字节，当作 float32 数组
  3. 移动前后各做一次，找出「解引用后内容发生变化」的指针
  4. 在每个变化的子对象里，列出变化的 float，看有没有 (x, y) 成对的

用法：py pos_ptr.py --dir 2
"""
import os
import sys
import time
import argparse
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
from nrtnet import ActClient

PTR_LO = 0x7da600000000
PTR_HI = 0x7da900000000
SCAN = 0x800        # fighter table 前 0x800 字节
DEREF = 0x400       # 每个指针解引用 0x400 字节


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


def bases():
    rec = S.load()
    return _addr(rec["self_cur"]) - 0x18, _addr(rec["opp_cur"]) - 0x18


def blk(rd, addr, n):
    try:
        res = rd.read_block(addr, n, chunk=256 * 1024)
    except Exception:
        return None
    raw = res[0] if isinstance(res, tuple) else res
    return raw if raw else None


def ptrs_of(rd, base):
    raw = blk(rd, base, SCAN)
    if not raw:
        return []
    out = []
    for o in range(0, len(raw) - 8, 8):
        v = struct.unpack_from("<Q", raw, o)[0]
        if PTR_LO <= v < PTR_HI:
            out.append((o, v))
    return out


def deref_map(rd, ptrs):
    """{offset: (ptr, float_array)}"""
    m = {}
    for o, p in ptrs:
        raw = blk(rd, p, DEREF)
        if not raw or len(raw) < 16:
            continue
        a = np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4").astype(np.float64)
        m[o] = (p, a)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=int, default=2)
    ap.add_argument("--show", type=int, default=25)
    args = ap.parse_args()

    rd, pid = reader()
    sb, ob = bases()
    print("pid %d  self %#x  opp %#x\n" % (pid, sb, ob))

    act = ActClient()
    R.tap(1024, 88)
    time.sleep(1.3)

    ps = ptrs_of(rd, sb)
    po = ptrs_of(rd, ob)
    print("self table 指针 %d 个；opp table 指针 %d 个" % (len(ps), len(po)))

    m0s = deref_map(rd, ps)
    m0o = deref_map(rd, po)
    print("可解引用 self %d / opp %d\n" % (len(m0s), len(m0o)))

    t = time.time()
    act.send("act1 %d" % args.dir)
    time.sleep(0.70)
    act.send("act1 8")
    time.sleep(0.32)

    m1s = deref_map(rd, ps)
    m1o = deref_map(rd, po)
    print("移动后重读 %.2fs\n" % (time.time() - t))

    for tag, m0, m1 in (("SELF", m0s, m1s), ("OPP", m0o, m1o)):
        print("======== %s ========" % tag)
        hits = 0
        for o in sorted(m0):
            p0, a0 = m0[o]
            if o not in m1:
                continue
            p1, a1 = m1[o]
            n = min(len(a0), len(a1))
            d = np.abs(a1[:n] - a0[:n])
            ok = np.isfinite(a0[:n]) & np.isfinite(a1[:n])
            d = np.where(ok, d, 0)
            idx = np.where(d > 0.05)[0]
            if not len(idx):
                continue
            hits += 1
            if hits > args.show:
                continue
            print("  table+%#05x -> obj %#x   变化 %d 槽:" % (o, p0, len(idx)))
            for i in idx[:12]:
                # 顺便看看后面 2 个 float 是否也像坐标（可能 32 字节步长的同一结构）
                print("      obj+%#05x  %14.5f -> %14.5f   (邻: %10.3f %10.3f)"
                      % (i * 4, a0[i], a1[i],
                         a0[i + 1] if i + 1 < n else 0, a0[i + 2] if i + 2 < n else 0))
        print("  -- %s 共 %d 个指针指向的对象发生了变化 --\n" % (tag, hits))


if __name__ == "__main__":
    main()
