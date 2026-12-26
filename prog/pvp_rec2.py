# -*- coding: utf-8 -*-
"""pvp 记录解析 v2：按 varint 四元组 (1, p, 1, <type>) 定位记录头。

★ 为什么不能用字节层 split(b"\\x00\\x00")
  记录末尾的 varint 常常是 0xCA 这种「续位字节」，必须吃下一个 0x00 才完整。
  字节层面切会把那个 0x00 归给分隔符 → 记录被截断、下一条首字节错位。
  正确做法：整段 body 当一条连续 varint 流（rec_varint.py 已验证「解完 0 剩余」），
  在 varint 序列上找记录头。

★ 记录头判据（来自 pvp_deep.py 的 hex）：
    ... 00 00 | 01 <p> 01 <type> <args...> | 00 00 00 00 | 01 <p'> 01 <type'> ...
  即 varint 三元组 (1, p, 1) 后紧跟 type。p 观察到只取 1/2。
  记录之间用若干个 0 填充，args 尾部的 0 是填充不是数据。

输出：type 直方图、每个 type 的 args 长度分布与样本、以及 (p, type) 联合分布。
"""
import collections
import glob
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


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


def peel2(f3):
    """剥掉 f3 里每段的 0a<L>（有的段套两层），返回 body 列表。"""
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


def split_records(v):
    """在 varint 序列上按 (1, p, 1, type) 切记录。返回 [(p, type, args), ...]。"""
    heads = []
    n = len(v)
    for i in range(n - 3):
        if v[i] == 1 and v[i + 1] in (1, 2, 3, 4, 5, 6, 7, 8) and v[i + 2] == 1:
            heads.append(i)
    recs = []
    for k, i in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else n
        p, ty = v[i + 1], v[i + 3]
        args = v[i + 4:end]
        while args and args[-1] == 0:
            args.pop()
        recs.append((p, ty, args))
    return recs


def main():
    files = sorted(glob.glob("../.cap/rec/*.pvp")) + sorted(glob.glob("../.cap/rec/pvp*.bin"))
    print("文件: %s\n" % [os.path.basename(f) for f in files])

    tot = 0
    ty_cnt = collections.Counter()
    p_cnt = collections.Counter()
    pt_cnt = collections.Counter()
    lens = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    per_seg = []

    for fp in files:
        raw = io.open(fp, "rb").read()
        top = parse(raw)[0]
        for f3 in [v for f, w, v in top if f == 3 and w == 2]:
            for si, seg in enumerate(peel2(f3)):
                v = varints(seg)
                recs = split_records(v)
                per_seg.append((os.path.basename(fp), si, len(seg), len(v), len(recs)))
                for p, ty, args in recs:
                    tot += 1
                    ty_cnt[ty] += 1
                    p_cnt[p] += 1
                    pt_cnt[(p, ty)] += 1
                    lens[ty][len(args)] += 1
                    if len(samples[ty]) < 4:
                        samples[ty].append((p, args[:18]))

    print("=== 每段统计（文件, 段, body字节, varint数, 记录数）===")
    for row in per_seg:
        print("  %-12s seg%d  %6d B  %6d varint  %5d rec" % row)

    print("\n总记录 %d" % tot)
    print("p 分布: %s" % p_cnt.most_common(10))

    print("\n=== type 直方图（全部 %d 种）===" % len(ty_cnt))
    for ty, n in ty_cnt.most_common(40):
        print("  type %-6d × %-6d  args长度 top: %s" %
              (ty, n, lens[ty].most_common(5)))

    print("\n=== 每个 type 的样本（p, 前18个args）===")
    for ty, n in ty_cnt.most_common(12):
        print("  type %d ×%d" % (ty, n))
        for p, a in samples[ty]:
            print("     p=%d %s" % (p, a))

    print("\n=== (p, type) 联合 top 20 ===")
    for (p, ty), n in pt_cnt.most_common(20):
        print("  p=%d type=%-6d × %d" % (p, ty, n))


if __name__ == "__main__":
    main()
