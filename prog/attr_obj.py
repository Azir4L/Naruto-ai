# -*- coding: utf-8 -*-
"""attr_obj.py —— 只统计「obj ∈ {17,33}（两个玩家）」的 <obj> <attr> <value> 三元组，
并对每个 attr 给出 value 直方图，用来判定哪一路属性是「动作/输入」通道。

判据：InputAction 有 29 个（含 *_stop），所以「动作通道」的 attr 应满足
      value 的 distinct 数 ≥ 10 且取值集中在 0..30。

用法：py -u prog/attr_obj.py
"""
import os
import sys
import glob
from collections import Counter, defaultdict


def varints(b):
    out = []
    i, n = 0, len(b)
    while i < n:
        sh = 0
        v = 0
        while i < n:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << sh
            if not (c & 0x80):
                break
            sh += 7
            if sh > 63:
                break
        out.append(v)
    return out


def _rv(b, i):
    sh, v = 0, 0
    n = len(b)
    while i < n:
        c = b[i]
        i += 1
        v |= (c & 0x7F) << sh
        if not (c & 0x80):
            return v, i
        sh += 7
        if sh > 63:
            return None, i
    return None, i


def _peel_one(b):
    """若整个 b 恰好是 0a <L> <L 字节>，返回内层；否则返回 None。"""
    if not b or b[0] != 0x0A:
        return None
    L, j = _rv(b, 1)
    if L is None or j + L != len(b):
        return None
    return b[j:j + L]


def top_fields(buf):
    """按 protobuf wire format 走一遍顶层，返回 [(field, wire, value)]。
    wire0 -> int，wire2 -> bytes，其它跳过。遇非法 tag 就停。"""
    out = []
    i, n = 0, len(buf)
    while i < n:
        tag, j = _rv(buf, i)
        if tag is None:
            break
        f, w = tag >> 3, tag & 7
        if f == 0 or w not in (0, 1, 2, 5):
            break
        if w == 0:
            v, j2 = _rv(buf, j)
            if v is None:
                break
            out.append((f, 0, v))
            i = j2
        elif w == 2:
            L, j2 = _rv(buf, j)
            if L is None or j2 + L > n:
                break
            out.append((f, 2, buf[j2:j2 + L]))
            i = j2 + L
        elif w == 1:
            if j + 8 > n:
                break
            out.append((f, 1, buf[j:j + 8]))
            i = j + 8
        else:
            if j + 4 > n:
                break
            out.append((f, 5, buf[j:j + 4]))
            i = j + 4
    return out


def bodies(path):
    """取 pvp 每一局的 varint 流：顶层 field3 → 按 0a<L> 切成 6 段 → 每段反复剥单层包装。"""
    buf = open(path, "rb").read()
    f3 = None
    for (f, w, v) in top_fields(buf):
        if f == 3 and w == 2 and isinstance(v, bytes) and (f3 is None or len(v) > len(f3)):
            f3 = v
    if f3 is None:
        return []

    segs = []
    i, n = 0, len(f3)
    while i < n:
        if f3[i] != 0x0A:
            i += 1
            continue
        L, j = _rv(f3, i + 1)
        if L and j + L <= n:
            segs.append(f3[j:j + L])
            i = j + L
        else:
            i += 1
    if not segs:
        segs = [f3]

    out = []
    for s in segs:
        cur = s
        for _ in range(8):
            nx = _peel_one(cur)
            if nx is None:
                break
            cur = nx
        if len(cur) > 200:
            out.append(cur)
    return out


def triples(vs, objs=(17, 33)):
    """扫 (obj, attr, value)：obj 在 objs 里，attr 取 100..255，value 取 0..255。"""
    out = []
    for k in range(len(vs) - 2):
        o, a, v = vs[k], vs[k + 1], vs[k + 2]
        if o in objs and 100 <= a <= 255 and v <= 255:
            out.append((o, a, v))
    return out


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    cap = os.path.join(os.path.dirname(here), ".cap", "rec")
    files = sorted(glob.glob(os.path.join(cap, "*.pvp"))) + \
            sorted(glob.glob(os.path.join(cap, "pvp*.bin")))
    if len(sys.argv) > 1:
        files = sys.argv[1:]
    print("[files] %d" % len(files))

    per_attr = defaultdict(Counter)      # attr -> Counter(value)
    per_attr_obj = defaultdict(Counter)  # attr -> Counter(obj)
    total = 0
    for f in files:
        for b in bodies(f):
            vs = varints(b)
            ts = triples(vs)
            total += len(ts)
            for (o, a, v) in ts:
                per_attr[a][v] += 1
                per_attr_obj[a][o] += 1
    print("[triples] %d    attrs %d" % (total, len(per_attr)))

    print("\n=== 按 attr 汇总（只列 distinct>=3 的） ===")
    rows = []
    for a, c in per_attr.items():
        d = len(c)
        if d >= 3:
            rows.append((a, d, sum(c.values()), c.most_common(8)))
    rows.sort(key=lambda r: -r[1])
    for (a, d, n, top) in rows:
        objs = per_attr_obj[a].most_common(3)
        print("  attr %-4d distinct=%-3d n=%-5d  obj=%s  top=%s" % (a, d, n, objs, top))

    print("\n=== 疑似动作通道（distinct>=8 且 value 全 <=40） ===")
    for a, c in per_attr.items():
        d = len(c)
        mx = max(c) if c else -1
        if d >= 8 and mx <= 40:
            print("  attr %-4d distinct=%-3d max=%-4d top=%s" % (a, d, mx, c.most_common(12)))


if __name__ == "__main__":
    main()
