# -*- coding: utf-8 -*-
"""穷举几种「自描述长度」语法，看哪种能把 body 完整走完。

思路：能被「从头走到底、恰好用完所有字节」的语法才可能是真的。
对每种语法记录：走过的记录数、是否耗尽、失败位置。

语法候选：
  G1  <len:1> <payload:len>
  G2  <len:1> <payload:len-1>
  G3  <len:uint16le> <payload:len>
  G4  <delta:1> then pairs (tag:1, varint value) until next delta
  G5  <tag:1> <varint value>  (无长度，靠 tag 归零判断记录边界)
  G6  <n:1> pairs×n, 每 pair 是 (field varint, value varint)
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


def rv(b, i):
    s = 0
    r = 0
    while i < len(b):
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if not (c & 0x80):
            break
    return r, i


def g1(body):
    i, n = 0, 0
    while i < len(body):
        L = body[i]
        if i + 1 + L > len(body):
            return n, False, i
        i += 1 + L
        n += 1
    return n, True, i


def g2(body):
    i, n = 0, 0
    while i < len(body):
        L = body[i]
        if L == 0 or i + L > len(body):
            return n, False, i
        i += L
        n += 1
    return n, True, i


def g3(body):
    i, n = 0, 0
    while i + 2 <= len(body):
        L = body[i] | (body[i + 1] << 8)
        if L == 0 or i + 2 + L > len(body):
            return n, False, i
        i += 2 + L
        n += 1
    return n, i == len(body), i


def g5(body):
    """tag:1 + varint value，tag==0 结束一条记录。"""
    i, n, cur = 0, 0, 0
    while i < len(body):
        tag = body[i]
        v, j = rv(body, i + 1)
        if j > len(body):
            return n, False, i
        i = j
        cur += 1
        if tag == 0:
            n += 1
            cur = 0
    return n, i == len(body), i


def g6(body):
    """<n:1> then n × (field varint, value varint)。"""
    i, n = 0, 0
    while i < len(body):
        cnt = body[i]
        i += 1
        if cnt == 0 or cnt > 40:
            return n, False, i
        ok = True
        for _ in range(cnt):
            f, i2 = rv(body, i)
            v, i3 = rv(body, i2)
            if i3 > len(body):
                ok = False
                break
            i = i3
        if not ok:
            return n, False, i
        n += 1
    return n, i == len(body), i


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    body = peel(stream)
    print("body %d B  n2=%d\n" % (len(body), n2))

    for name, fn in (("G1 len1+payload", g1), ("G2 len1(incl)+payload", g2),
                     ("G3 uint16le+payload", g3), ("G5 tag1+varint", g5),
                     ("G6 n1+pairs", g6)):
        n, done, pos = fn(body)
        tag = "★ 完整走完" if done else "在 %d B 处断" % pos
        print("  %-22s 记录 %4d  %s" % (name, n, tag))

    # G5 若接近，看记录数是否 ≈ n2
    n5, done5, pos5 = g5(body)
    if n5:
        print("\n  G5 记录数 %d / n2 %d = %.2f" % (n5, n2, n5 / n2))

    # 看看 tag 的取值分布（G5 前提）
    print("\n=== tag 取值分布（按 G5 的走法）===")
    i = 0
    tags = collections.Counter()
    while i < len(body):
        try:
            tag = body[i]
            v, j = rv(body, i + 1)
        except Exception:
            break
        if j > len(body):
            break
        tags[tag] += 1
        i = j
    print("  %s" % tags.most_common(12))


if __name__ == "__main__":
    main()
