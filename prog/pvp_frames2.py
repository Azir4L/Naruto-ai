# -*- coding: utf-8 -*-
"""确认录像就是「逐帧 + 逐输入」日志：
  1. type 499 的帧号序列（args=[0, n, 1, 64]）是否稠密覆盖整局
  2. type 145 的 args 序列（args=[0, n]）长什么样
  3. 同一套解析器能不能直接吃 LocalRecord 的 stream（63 个文件）

★ 记录格式（已确认）：
    `01 <p> 01 <type> 00 <payload...>`
  在 varint 序列上按 (1, p∈{1,2}, 1) 找记录头，args 取头后 4 位到下一个头。
  记录之间用 0 填充（尾部 0 要剥掉）。
★ type 语义（待证）：
    499 = 帧同步心跳，args=[0, 帧号, 1, 64]，帧号 +1
    145 = 输入/动作，args=[0, n]
    144 = 开局初始化，args=[2, 74]（每段各一次）
"""
import collections
import glob
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse

P_OK = (1, 2)


def varints(b):
    out = []
    i, n = 0, len(b)
    while i < n:
        v, s, j = 0, 0, 0
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                break
        out.append(v)
    return out


def split_records(v):
    """返回 [(p, type, args)]，p 只认 1/2，尾部 0 剥掉。"""
    heads = [i for i in range(len(v) - 3)
             if v[i] == 1 and v[i + 1] in P_OK and v[i + 2] == 1]
    recs = []
    for k, i in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(v)
        args = v[i + 4:end]
        while args and args[-1] == 0:
            args.pop()
        recs.append((v[i + 1], v[i + 3], args))
    return recs


def peel2(f3):
    segs, i = [], 0
    while i < len(f3) and f3[i] == 0x0A:
        L, j = rv(f3, i + 1)
        seg = f3[j:j + L]
        if len(seg) >= 2 and seg[0] == 0x0A:
            L2, j2 = rv(seg, 1)
            seg = seg[j2:j2 + L2]
        segs.append(seg)
        i = j + L
    return segs


def show_seg(name, v, limit=26):
    recs = split_records(v)
    seq = collections.defaultdict(list)
    ops = collections.defaultdict(list)
    for p, ty, args in recs:
        if ty == 499 and len(args) >= 2:
            seq[p].append(args[1])
        elif ty not in (499,) and args:
            ops[ty].append((p, args))
    print("  %s  varint %d  记录 %d" % (name, len(v), len(recs)))
    for p in sorted(seq):
        s = seq[p]
        dens = len(set(s)) / (max(s) - min(s) + 1) if s and max(s) > min(s) else 0.0
        gaps = collections.Counter(s[i + 1] - s[i] for i in range(len(s) - 1))
        print("    499 p=%d  %d..%d  条 %d  唯一 %d  稠密 %.3f  步长top %s"
              % (p, min(s), max(s), len(s), len(set(s)), dens, gaps.most_common(5)))
        print("        前%d: %s" % (limit, s[:limit]))
    for ty in sorted(ops, key=lambda k: -len(ops[k]))[:4]:
        lst = ops[ty]
        ps = collections.Counter(p for p, _ in lst)
        print("    type %-4d ×%-5d p=%s" % (ty, len(lst), dict(ps)))
        print("        前%d: %s" % (limit, [a for _, a in lst[:limit]]))
    return recs


def main():
    print("=" * 70)
    print("【一】.pvp（真人对战录像）")
    print("=" * 70)
    for fp in sorted(glob.glob("../.cap/rec/*.pvp")) + sorted(glob.glob("../.cap/rec/pvp*.bin")):
        raw = io.open(fp, "rb").read()
        top = parse(raw)[0]
        segs = []
        for f3 in [v for f, w, v in top if f == 3 and w == 2]:
            segs += peel2(f3)
        print("\n文件 %s  段 %d" % (os.path.basename(fp), len(segs)))
        for si, seg in enumerate(segs):
            show_seg("seg%d %d B" % (si, len(seg)), varints(seg))

    print("\n" + "=" * 70)
    print("【二】LocalRecord（63 个文件）能否用同一套解析器")
    print("=" * 70)
    files = sorted(f for f in glob.glob("../.cap/rec/2026_*"))
    print("文件数 %d" % len(files))
    for fp in files[:3]:
        raw = io.open(fp, "rb").read()
        top = parse(raw)[0]
        blks = [v for f, w, v in top if f == 3 and w == 2]
        print("\n文件 %s  块 %d" % (os.path.basename(fp), len(blks)))
        for bi, blk in enumerate(blks):
            items = parse(blk)[0]
            stream = [v for f, w, v in items if f == 1 and w == 2]
            n2 = [v for f, w, v in items if f == 2 and w == 0]
            ts = [v for f, w, v in items if f == 6 and w == 5]
            if not stream:
                print("  块%d 无 stream" % bi)
                continue
            v = varints(stream[0])
            print("  块%d stream %d B  n2=%s  戳 %d  变 %d varint"
                  % (bi, len(stream[0]), n2[0] if n2 else "?", len(ts), len(v)))
            show_seg("    body", v, limit=14)


if __name__ == "__main__":
    main()
