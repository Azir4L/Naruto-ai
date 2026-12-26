#!/usr/bin/env python
"""
orbscan3.py —— 奥义点内存定位（全 rw 段两趟差分 + Lua 整数签名）

和前两版的区别
--------------
- 读法：`nrtread` 的 B 命令（二进制块 256 KB/次，实测 5~20 MB/s），
  全 rw 段 3.0 GB 一趟约 5~10 分钟；旧的 hex `W` 只有 0.9 MB/s。
- 签名：xLua 的整数 TValue = `[int32 value][int32 0]`。血量字段
  (`0x7893f0472018`) 就是这个布局，奥义点若同源也必须满足。
- 差分：**两趟全扫**，中间用「替身」把 4 变成 3（命中再变回 4），
  **不点复位**（复位会重建对象）。第一趟收集 `v==4 && next==0`，
  第二趟只在第一趟的候选地址上验 `v==3`，第三趟再验回 `v==4`。

用法
----
    py orbscan3.py                 # 完整三趟
    py orbscan3.py --max-seg-mb 400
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


def rw_segments(pid):
    out = R.su("cat /proc/%d/maps" % pid).stdout
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or not p[1].startswith("rw"):
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if hi > lo:
            rows.append((lo, hi))
    rows.sort()
    return rows


def scan(reader, segs, want, only=None, tag="", max_seg_mb=0):
    """扫描 want 状态。
    only=None  -> 全段找 `v==want && next==0`
    only=set   -> 只在这些地址上验 `v==want`
    返回 (地址列表, 覆盖的段数)。"""
    hits = []
    total = sum(h - l for l, h in segs)
    done = 0
    t0 = time.time()
    for lo, hi in segs:
        size = hi - lo
        if max_seg_mb and size > (max_seg_mb << 20):
            done += size
            continue
        try:
            buf, bad = reader.read_block(lo, size)
        except Exception as e:
            print("  [%s] 读段失败 %#x+%.1fMB: %s" % (tag, lo, size / 1e6, e), flush=True)
            done += size
            continue
        arr = np.frombuffer(buf, dtype="<i4")
        if only is None:
            idx = np.nonzero((arr[:-1] == want) & (arr[1:] == 0))[0]
            for i in idx:
                hits.append(lo + int(i) * 4)
        else:
            # 段内有候选才细查
            base = lo
            cand_local = [(a - base) >> 2 for a in only if base <= a < hi]
            if cand_local:
                loc = np.asarray(cand_local, dtype=np.int64)
                ok = arr[loc] == want
                for k in np.nonzero(ok)[0]:
                    hits.append(base + int(loc[k]) * 4)
        done += size
        if (done >> 20) % 512 < (size >> 20):
            el = time.time() - t0
            print("  [%s] %.0f/%.0f MB  %.1f MB/s  存活 %d"
                  % (tag, done / 1e6, total / 1e6, done / 1e6 / max(el, 1e-6), len(hits)),
                  flush=True)
    print("  [%s] 完成：%.0f MB, %d 候选, %.0fs"
          % (tag, done / 1e6, len(hits), time.time() - t0), flush=True)
    return hits


def orbs_now():
    return int(O.orbs(R.grab()))


def to_state(act, want, tries=6):
    for _ in range(tries):
        c = orbs_now()
        if c == want:
            return c
        if c > want:                       # 掉 1 点：挨打 -> 替身
            P.set_switch(P.SW_ENEMY_ATK, True)
            time.sleep(2.0)
            act.tap("sub")
            time.sleep(0.9)
            P.set_switch(P.SW_ENEMY_ATK, False)
        else:                              # 涨 1 点：拉过来 -> 命中
            P.summon_enemy()
            time.sleep(0.5)
            act.tap("skill1")
            time.sleep(1.4)
    return orbs_now()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-seg-mb", type=int, default=0)
    ap.add_argument("--save", default=CACHE)
    ap.add_argument("--skip-first", action="store_true")
    args = ap.parse_args()

    r = nrtread.Reader()
    pid = r.pid()
    from nrt_rollout import Act
    act = Act()
    segs = rw_segments(pid)
    print("pid %d  rw 段 %d 个 总 %.1f MB" % (pid, len(segs), sum(h - l for l, h in segs) / 1e6), flush=True)

    if args.skip_first and os.path.exists(args.save):
        cands = [int(x, 0) for x in json.load(open(args.save))]
        print("载入候选 %d" % len(cands), flush=True)
    else:
        o = to_state(act, 4)
        print("== 状态 A  orbs=%d" % o, flush=True)
        if o != 4:
            print("!! 调不到 4")
            act.close(); r.close(); return
        cands = scan(r, segs, 4, None, "A:4", args.max_seg_mb)
        json.dump(["%#x" % a for a in cands], open(args.save, "w"))
        print("  已存 %s" % args.save, flush=True)

    if not cands:
        act.close(); r.close(); return

    o = to_state(act, 3)
    print("== 状态 B  orbs=%d  候选 %d" % (o, len(cands)), flush=True)
    if o != 3:
        print("!! 调不到 3")
        act.close(); r.close(); return
    s = set(cands)
    cands = scan(r, segs, 3, s, "B:3", args.max_seg_mb)
    print("  4->3 存活 %d" % len(cands), flush=True)
    if cands:
        json.dump(["%#x" % a for a in cands], open(args.save, "w"))

    if not cands:
        act.close(); r.close(); return

    o = to_state(act, 4)
    print("== 状态 A2 orbs=%d  候选 %d" % (o, len(cands)), flush=True)
    if o != 4:
        print("!! 调不回 4")
        act.close(); r.close(); return
    cands = scan(r, segs, 4, set(cands), "A2:4", args.max_seg_mb)
    print("  3->4 存活 %d" % len(cands), flush=True)

    print("\n最终候选 %d" % len(cands))
    for a in cands[:300]:
        print("  %#x" % a)
    if cands:
        json.dump(["%#x" % a for a in cands], open(args.save, "w"))
        print("写入", args.save)
    act.close(); r.close()


if __name__ == "__main__":
    main()
