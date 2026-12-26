#!/usr/bin/env python
"""
orbscan2.py —— 奥义点内存定位（全 rw 段、二进制块读、Lua 整数签名）

关键设计
--------
1) 读法：`nrtread` 的 B 命令（二进制块，256 KB/次）实测 **20 MB/s**，
   全 rw 段 3.1 GB 约 155 s；旧的 hex W 命令只有 0.9 MB/s。
2) 签名：xLua 的整数 TValue 是 8 字节 —— 低 4 字节 = 值，高 4 字节 = 0。
   HP 字段（`0x7893f0472018`）就是这个布局。奥义点若同源，必须满足
   `word[i] == 4 && word[i+1] == 0`。这一条就能砍掉绝大多数纯 0。
3) 翻页差分：只做 4 <-> 3 的交替，**不动复位**，避免对象重建：
       4 -> 3：开「敌人攻击」挨一下 -> 点替身
       3 -> 4：改变敌人位置 -> 点一技能命中（命中 +1 奥义点）
   每一轮只重读「含候选的 4 KB 页」，所以后续轮次几乎不花时间。

用法
----
    py orbscan2.py --full            # 全 rw 段首轮筛选（慢，~155 s）
    py orbscan2.py --cycles 3        # 用上次的候选文件继续收敛
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread
import relaunch as R
import orbs_hud as O
import panel as P

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "orb_cand.json")
PAGE = 4096


# --------------------------------------------------------------- 内存

def rw_segments(pid):
    out = R.su("cat /proc/%d/maps" % pid).stdout
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or not p[1].startswith("rw"):
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        rows.append((lo, hi))
    rows.sort()
    return rows


def lua_int_hits(arr, want):
    """在 int32 数组里找 (v == want) & (v_next == 0) 的位置（字索引）。"""
    a = arr[:-1]
    b = arr[1:]
    return np.nonzero((a == want) & (b == 0))[0]


def scan_value(reader, segs, want, addrs=None, verbose=True):
    """want 状态下的候选。
    addrs=None -> 全段扫；否则只读覆盖这些地址的 4 KB 页。"""
    hits = []
    if addrs is None:
        total = sum(h - l for l, h in segs)
        done = 0
        t0 = time.time()
        for lo, hi in segs:
            size = hi - lo
            if size <= 0:
                continue
            try:
                buf, bad = reader.read_block(lo, size)
            except Exception as e:
                print("  读段失败 %#x-%#x: %s" % (lo, hi, e))
                continue
            arr = np.frombuffer(buf, dtype="<i4")
            idx = lua_int_hits(arr, want)
            for i in idx:
                hits.append(lo + int(i) * 4)
            done += size
            if verbose and (done >> 20) % 512 < (size >> 20):
                el = time.time() - t0
                print("    %.0f/%.0f MB  %.1f MB/s  候选 %d"
                      % (done / 1e6, total / 1e6, done / 1e6 / max(el, 1e-6), len(hits)),
                      flush=True)
    else:
        pages = sorted(set(a & ~(PAGE - 1) for a in addrs))
        for i, pg in enumerate(pages):
            try:
                buf, _ = reader.read_block(pg, PAGE)
            except Exception:
                continue
            arr = np.frombuffer(buf, dtype="<i4")
            for j in range(len(arr) - 1):
                if arr[j] == want and arr[j + 1] == 0:
                    hits.append(pg + j * 4)
        if verbose:
            print("    翻了 %d 页 -> %d 候选" % (len(pages), len(hits)))
    return hits


# --------------------------------------------------------------- 动作

def make_sub(act):
    """4 -> 3：挨一下再点替身。"""
    P.set_switch(P.SW_ENEMY_ATK, True)
    time.sleep(2.2)
    act.tap("sub")
    time.sleep(0.9)
    P.set_switch(P.SW_ENEMY_ATK, False)


def make_hit(act):
    """3 -> 4：把敌人拉到身边打一技能（命中 +1 奥义点）。"""
    P.summon_enemy()
    time.sleep(0.5)
    act.tap("skill1")
    time.sleep(1.4)


def orbs_now():
    return int(O.orbs(R.grab()))


def ensure_orbs(act, want, tries=6):
    for _ in range(tries):
        cur = orbs_now()
        if cur == want:
            return cur
        if cur > want:
            make_sub(act)
        else:
            make_hit(act)
    return orbs_now()


# --------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--save", default=CACHE)
    args = ap.parse_args()

    r = nrtread.Reader()
    pid = r.pid()
    print("pid", pid, flush=True)

    from nrt_rollout import Act
    act = Act()

    addrs = None
    if not args.full and os.path.exists(args.save):
        addrs = [int(x, 0) for x in json.load(open(args.save))]
        print("载入 %d 个候选（--full 可重扫）" % len(addrs))
        segs = rw_segments(pid)
    else:
        segs = rw_segments(pid)
        print("rw 段 %d 个 总 %.1f MB" % (len(segs), sum(h - l for l, h in segs) / 1e6), flush=True)

    # ---- 状态 A：奥义点 4
    o = ensure_orbs(act, 4)
    print("== A 状态 orbs=%d" % o, flush=True)
    if o != 4:
        print("!! 无法把奥义点调到 4，退出")
        act.close()
        r.close()
        return
    addrs = scan_value(r, segs, 4, addrs=addrs)
    print("A 段存活: %d" % len(addrs), flush=True)

    # ---- 交替收敛
    for k in range(args.cycles):
        o = ensure_orbs(act, 3)
        print("== B%d 状态 orbs=%d" % (k, o), flush=True)
        if o != 3:
            print("!! 无法调到 3")
            break
        tmp = scan_value(r, segs, 3, addrs=addrs, verbose=False)
        # scan_value 在页模式下会扫描整页所有位置，所以要取交集
        keep = set(tmp)
        addrs = [a for a in addrs if a in keep]
        print("  3 状态存活: %d" % len(addrs), flush=True)
        if not addrs:
            break

        o = ensure_orbs(act, 4)
        print("== A%d 状态 orbs=%d" % (k, o), flush=True)
        if o != 4:
            print("!! 无法调回 4")
            break
        tmp = set(scan_value(r, segs, 4, addrs=addrs, verbose=False))
        addrs = [a for a in addrs if a in tmp]
        print("  4 状态存活: %d" % len(addrs), flush=True)
        if not addrs:
            break

    print("\n最终候选 %d" % len(addrs))
    for a in addrs[:200]:
        print("  %#x" % a)
    if addrs:
        os.makedirs(os.path.dirname(args.save), exist_ok=True)
        json.dump(["%#x" % a for a in addrs], open(args.save, "w"))
        print("写入", args.save)
    act.close()
    r.close()


if __name__ == "__main__":
    main()
