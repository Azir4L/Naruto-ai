# -*- coding: utf-8 -*-
"""在 varint 序列里用「模板搜索」定位帧边界。

已知（rec_varint.py）：
  前 24 个 varint = `0 0 4 2 1 145 0 100 0 1 146 0 0 0 1 179 0 1 0 1 178 14931 0 0`
  之后逐位重复同一串 —— 说明这是「初始化段」，长度 22（末 2 个 0,0 是下一段开头）

做法：
  1. 用前 22 个 varint 当模板 T，在整条序列里搜 T 出现的所有位置
  2. 若位置间隔恒为某个值 → 该值就是「一帧的 varint 数」，帧长固定
  3. 若间隔变化 → 帧是变长的，用「值 == 14931 或某个哨兵」定位
  4. 顺便统计：序列里出现次数最多的 8 长窗口，看是否比随机更密
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


def varints(b):
    out = []
    i = 0
    n = len(b)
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


def find_all(seq, tpl, limit=4000):
    L = len(tpl)
    hits = []
    for i in range(len(seq) - L + 1):
        if seq[i:i + L] == tpl:
            hits.append(i)
        if len(hits) >= limit:
            break
    return hits


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    ts = [v for f, w, v in it if f == 6 and w == 5]
    body = peel(stream)
    seq = varints(body)
    print("varint %d  n2=%d  ts=%d" % (len(seq), n2, len(ts)))

    # 找最长重复前缀：从位置 a、b 开始的最长公共子串
    print("\n=== 最长公共前缀搜索（从 0 与其它位置）===")
    best = (0, 0)
    tpl = seq[:24]
    for b in range(1, len(seq)):
        k = 0
        while b + k < len(seq) and k < len(tpl) and seq[k] == seq[b + k]:
            k += 1
        if k > best[0]:
            best = (k, b)
    print("  与前缀最长的重复：长度 %d，起始位置 %d" % best)
    k, b = best
    print("  前缀前 %d 个: %s" % (k, seq[:k]))
    print("  位置 %d 起 %d 个: %s" % (b, k, seq[b:b + k]))

    TL = k if k >= 6 else 22
    tpl = seq[:TL]
    hits = find_all(seq, tpl)
    print("\n=== 模板 T=%s（长度 %d）出现 %d 次 ===" % (tpl, TL, len(hits)))
    print("  位置: %s" % hits[:40])
    gaps = collections.Counter(b2 - a for a, b2 in zip(hits, hits[1:]))
    print("  间隔分布 top12: %s" % gaps.most_common(12))

    # 换哨兵：用单个高频大值或某个值做标记
    print("\n=== 各值出现位置的间隔集中度（找「帧起哨兵」）===")
    for v in (0, 1, 14931, 145, 146, 179, 178, 100, 64, 499):
        pos = [i for i, x in enumerate(seq) if x == v]
        if len(pos) < 20:
            continue
        g = collections.Counter(b2 - a for a, b2 in zip(pos, pos[1:]))
        tot = len(pos) - 1
        top = g.most_common(4)
        conc = top[0][1] / tot if tot else 0
        print("  值%-7d 出现 %4d 次  最常见间隔 %-22s 集中度 %.2f" %
              (v, len(pos), str(top), conc))


if __name__ == "__main__":
    main()
