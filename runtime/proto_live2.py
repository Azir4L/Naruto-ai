# -*- coding: utf-8 -*-
"""proto_live2.py —— 实战里找**活的** FighterState，判据不再依赖血量真值。

为什么需要它
------------
历史上把 protobuf blob 判死，用的都是「血量掉了吗」这一条真值。但血量表地址
（`htable.read_pair()`）是训练场标定出来的，实战里返回 `None`，于是：
    训练场里 AI 不实例化 → 没有 blob；
    实战里有 blob       → 没有可用的血量真值。
两件事永远碰不到一起 —— 判据本身就是错的。

新判据：**自证时序**。一个活的状态对象，只要游戏在跑，它内部一定有字段在动：
    `time_left`（倒计时，每帧减）
    `skill1_cd` / `skill2_cd` / `substitute_cd`（放完技能就开始递减）
    `cur_frame` / `available_frame_input`（动作帧）
    `hp`（掉血时变）
不需要任何外部真值 —— 连读 N 拍，**只要有任意字段变过就算活**。

用法
----
    py proto_live2.py --find                # 全量扫一遍，对每个命中做 8 拍复核
    py proto_live2.py --find --secs 8 --gap 0.35 --rounds 2
    py proto_live2.py --watch 0xADDR --secs 20   # 只盯一个地址，长时间看它动没动
"""

from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import nrtread as NR
import relaunch as R

# proto_find 里已有 varint / patterns / segs / decode_fighter
import proto_find as PF

MAXB = 256 * 1024


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def dec_best(raw, sch, span=16):
    """在 raw 的 0..span 每个偏移上各试解一次，取解出字段最多的那个。

    为什么要试偏移：`find_jobs()` 返回的是「hp 字段的 tag 字节」位置，
    而那**不是消息起点**（FighterState 里 char_id=1、pos=2、distance_*=3..10
    都排在 hp=12 前面）。差几个字节就会把整条消息解成 0 个字段 ——
    22:16 那局「找到活对象但一行没采到」就是这个原因。
    """
    best = (None, 0, raw)
    limit = min(span, max(0, len(raw) - 8))
    for o in range(limit + 1):
        try:
            d = PF.decode_fighter(raw[o:], sch)
        except Exception:
            continue
        if isinstance(d, dict) and len(d) > best[1]:
            best = (d, len(d), raw[o:])
    return best


def dec(rd, addr, sch, span=512):
    """把 addr 起的 span 字节读出来，按最优偏移解一个 FighterState。"""
    try:
        raw = bytes(rd.block_bin(addr, span))
    except Exception:
        return None, 0, b""
    return dec_best(raw, sch)


def dec_at(rd, addr, sch, span=512):
    return dec(rd, addr, sch, span)


def sig(d):
    """把解出来的字段压成一个可比较的签名（只保留标量，丢掉嵌套消息）。"""
    out = []
    for k in sorted(d.keys()):
        v = d[k]
        if isinstance(v, (int, float, str, bool)):
            out.append((k, v))
        elif isinstance(v, list):
            out.append((k, tuple(str(x) for x in v)))
    return tuple(out)


def watch(rd, addr, sch, secs=8.0, gap=0.35):
    """连读 secs 秒，返回 (变过的字段集合, 采样次数, 最后一次解出的字段数)。"""
    prev = None
    moved = set()
    n = 0
    nf = 0
    t0 = time.time()
    while time.time() - t0 < secs:
        d, k, _ = dec(rd, addr, sch)
        n += 1
        if d:
            nf = max(nf, k)
            s = dict(sig(d))
            if prev is not None:
                for key in s:
                    if key in prev and prev[key] != s[key]:
                        moved.add(str(key))
                for key in prev:
                    if key not in s:
                        moved.add(str(key) + "(gone)")
            prev = s
        time.sleep(gap)
    return moved, n, nf


def find_jobs(rd, sch, min_mb=4.0, max_mb=None, limit=400):
    """复用 proto_find 的字节模式扫描，把命中地址都收集回来。"""
    segs = PF.segs(min_mb=min_mb)
    if max_mb:
        segs = [s for s in segs if (s[1] - s[0]) <= max_mb * 1048576] or segs
    pats = [p[1] if isinstance(p, tuple) else p for p in PF.patterns([PF.HP_FULL])]
    hits = []
    for lo, hi in segs:
        cur = lo
        while cur < hi:
            n = min(MAXB, hi - cur)
            try:
                buf = bytes(rd.block_bin(cur, n))
            except Exception:
                cur += n
                continue
            for pat in pats:
                i = buf.find(pat)
                while i >= 0:
                    a = cur + i - 1          # tag 在 varint 前一个字节
                    if a not in hits:
                        hits.append(a)
                        if len(hits) >= limit:
                            return hits
                    i = buf.find(pat, i + 1)
            cur += n
    return hits


def dec_wide(rd, addr, sch, back=1024, span=2560, scan=1400):
    """从 addr 往前 back 字节开始读 span 字节，在 0..scan 每个偏移试解，返回最优。

    ★ 为什么必须往前读：`find_jobs()` 命中的是 **hp 字段的 tag 字节**，而
    FighterState 里 hp=12 之前还排着 char_id=1 / pos=2 / distance_x..z=3..10 /
    is_liedown=18 之后的 stun_frame 等，整条消息可达 1~2 KB。
    只从 tag 处往后读 512 字节 → 前置字段全丢，字段数从 28 掉到 17~22，
    而且 hp/mp 这类前缀字段直接解不出来（22:50 那局 92.8% 的帧 hp=None
    就是这个原因，不是对象死了）。

    返回 (dict, 字段数, 消息起点绝对地址)。
    """
    lo = max(0, addr - back)
    try:
        raw = bytes(rd.block_bin(lo, span))
    except Exception:
        return None, 0, addr
    best = (None, 0, addr)
    limit = min(scan, max(0, len(raw) - 8))
    for o in range(limit + 1):
        try:
            d = PF.decode_fighter(raw[o:], sch)
        except Exception:
            continue
        if isinstance(d, dict) and len(d) > best[1]:
            best = (d, len(d), lo + o)
    return best


def dec_fixed(rd, msg_addr, sch, span=1600):
    """消息起点已知后，每帧只读一小段直接解 —— 定位一次、之后便宜。"""
    try:
        raw = bytes(rd.block_bin(msg_addr, span))
    except Exception:
        return None, 0
    try:
        d = PF.decode_fighter(raw, sch)
    except Exception:
        return None, 0
    if not isinstance(d, dict):
        return None, 0
    return d, len(d)


def find_jobs_any(rd, sch, min_mb=4.0, max_mb=None, limit=800, lo=50000, hi=3200000):
    """按「field12 tag + 任意 3/4 字节 varint 且值在 [lo,hi]」找 hp 字段位置。

    比 `find_jobs()` 慢一点（要逐字节判 varint），但**不依赖满血**，
    整局任何时刻都能扫。
    """
    lo = int(lo)
    hi = int(hi)
    segs = PF.segs(min_mb=min_mb)
    if max_mb:
        segs = [s for s in segs if (s[1] - s[0]) <= max_mb * 1048576] or segs
    hits = []
    for a, b in segs:
        cur = a
        while cur < b:
            n = min(MAXB, b - cur)
            try:
                buf = bytes(rd.block_bin(cur, n))
            except Exception:
                cur += n
                continue
            i = buf.find(b"\x60")
            while i >= 0 and i + 5 <= len(buf):
                v = 0
                sh = 0
                j = i + 1
                ok = True
                for k in range(4):
                    if j >= len(buf):
                        ok = False
                        break
                    c = buf[j]
                    v |= (c & 0x7F) << sh
                    sh += 7
                    j += 1
                    if not (c & 0x80):
                        break
                if ok and lo <= v <= hi and j - i <= 5:
                    if len(hits) < limit:
                        hits.append(cur + i - 1)   # 与 find_jobs 对齐：返回 tag 前一个字节
                i = buf.find(b"\x60", i + 1)
            cur += n
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--watch", default=None)
    ap.add_argument("--secs", type=float, default=8.0)
    ap.add_argument("--gap", type=float, default=0.35)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-mb", type=float, default=None)
    ap.add_argument("--limit", type=int, default=400)
    a = ap.parse_args()

    sch = PF.load_schema()
    RD = NR.Reader()
    pid = int(R.pid())
    print("[live2] pid=%d focus=%s" % (pid, R.focus()[:70]))

    targets = []
    if a.watch:
        targets = [int(x, 16) for x in a.watch.split(",")]
    elif a.find:
        t0 = time.time()
        targets = find_jobs(RD, sch, a.min_mb, a.max_mb if a.max_mb else None, a.limit)
        print("[live2] 扫描 %.1fs，hp 模式命中 %d 个" % (time.time() - t0, len(targets)))
    else:
        print("[live2] 需要 --find 或 --watch")
        return 2

    alive = []
    for addr in targets:
        moved, n, nf = watch(RD, addr, sch, a.secs, a.gap)
        tag = "★活" if moved else "静止"
        print("  0x%-14x 字段 %2d 采样 %2d  变 %2d 个 %-60s %s"
              % (addr, nf, n, len(moved),
                 (",".join(sorted(moved)[:6]))[:60], tag))
        if moved:
            alive.append((addr, sorted(moved)))

    print("\n[live2] 活的 %d 个 / 共 %d 个" % (len(alive), len(targets)))
    for addr, mv in alive:
        print("  ★ 0x%x  变化字段: %s" % (addr, ", ".join(mv)))
    RD.close()
    return 0 if alive else 1


if __name__ == "__main__":
    raise SystemExit(main())
