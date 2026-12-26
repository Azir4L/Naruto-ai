# -*- coding: utf-8 -*-
"""在 varint 序列上找帧周期，并把一帧的字段名对齐。

关键观察（rec_varint.py）：
  前 60 个 varint = `0 0 4 2 1 145 0 100 0 1 146 0 0 0 1 179 0 1 0 1 178 14931 0 0`
                    然后从第 24 个开始**逐位重复**同一串
  → 帧长 = 23（或 24），且首尾的 0/0 是帧分隔

做法：
  1. 用 self-similarity 在 varint 序列上找最短重复周期 P
  2. 按 P 切成帧，逐列统计取值 → 若某列恒定/集中在少数值，即字段
  3. 把「几乎恒定」的列标为常量，把「值域 0..26」的列标为候选动作 id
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


def best_period(seq, lo=3, hi=60):
    """返回 (P, 相同率)。用「同位置值相等的比例」当判据。"""
    best = (0, 0.0)
    for P in range(lo, hi + 1):
        n = len(seq) - P
        if n <= 0:
            continue

        def eq(a, b):
            return a == b

        same = sum(1 for i in range(n) if eq(seq[i], seq[i + P]))
        r = same / n
        if r > best[1]:
            best = (P, r)
    return best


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
    print("varint %d 个  n2=%d  ts=%d" % (len(seq), n2, len(ts)))

    P, r = best_period(seq)
    print("\n=== 周期搜索（3..60）===")
    print("  最佳 P=%d  同位置相等率 %.3f  （随机基线约 %.3f）" % (P, r, 1.0 / (len(set(seq)) + 1)))

    # 列几个候选
    res = []
    for p in range(3, 61):
        n = len(seq) - p
        same = sum(1 for i in range(n) if seq[i] == seq[i + p])
        res.append((same / n, p))
    print("\n  top8: %s" % ["P=%d %.3f" % (p, v) for v, p in sorted(res, reverse=True)[:8]])

    for PP in (P, 23, 24):
        if PP < 3:
            continue
        nf = len(seq) // PP
        print("\n=== 按 P=%d 切帧：%d 帧（n2=%d）===" % (PP, nf, n2))
        cols = []
        for k in range(PP):
            col = [seq[f * PP + k] for f in range(nf)]
            c = collections.Counter(col)
            cols.append((len(c), c.most_common(3), min(col), max(col)))
        for k, (nu, top, lo, hi) in enumerate(cols):
            mark = ""
            if nu == 1:
                mark = "  ← 常量"
            elif hi <= 26 and nu <= 27:
                mark = "  ← 候选动作 id 域"
            print("  col%2d 唯一%3d  范围[%d,%d]  top%s%s" % (k, nu, lo, hi, top, mark))


if __name__ == "__main__":
    main()
