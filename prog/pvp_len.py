# -*- coding: utf-8 -*-
"""`.pvp` 的 6 段是不是 `<len:1><payload>` 结构？逐段验 G1 走法。

线索（decode_pvp* 已解出）：
  顶层 `top.f3` = 70545 B，解出 6 个 `0a <L>` 子消息（20781/18434/7682/14508/7442/1678 B）
  子消息里能分出「记录」，典型原文：
     7   01 01 01 90 01 02 ca
     9   01 01 01 f3 03 00 01 01 40
    15   02 01 01 91 01 00 4c 01 01 f3 03 00 12 01 40
  三个例子的「首字节」恰好等于「其后字节数」→ 强烈提示 `<len:1><payload>`。

判据：如果真是 G1，每段都能被完整走完（消耗 == 段长），且每段记录数 ≈ 330（6 段合计 1989）。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def peel_all(b, depth=0):
    """把连续的 `0a <L>` 一层层剥开，返回最内层列表。"""
    out = []
    i = 0
    while i < len(b):
        if b[i] != 0x0A:
            return out, b[i:]
        L, j = rv(b, i + 1)
        if L <= 0 or j + L > len(b):
            return out, b[i:]
        out.append(b[j:j + L])
        i = j + L
    return out, b""


def g1(seg):
    """<len:1><payload:len> 走法。返回 (records, consumed, ok)。"""
    recs = []
    i = 0
    n = len(seg)
    while i < n:
        L = seg[i]
        if L == 0 or i + 1 + L > n:
            return recs, i, False
        recs.append(seg[i + 1:i + 1 + L])
        i += 1 + L
    return recs, i, True


def g1b(seg):
    """<len:1>，len 含长度字节本身。"""
    recs = []
    i = 0
    n = len(seg)
    while i < n:
        L = seg[i]
        if L < 2 or i + L > n:
            return recs, i, False
        recs.append(seg[i + 1:i + L])
        i += L
    return recs, i, True


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/pvp1.bin"
    raw = io.open(fp, "rb").read()
    top = parse(raw)[0]
    f3 = [v for f, w, v in top if f == 3 and w == 2]
    print("文件 %d B  top.f3 %d 个" % (len(raw), len(f3)))
    if not f3:
        print("没有 f3")
        return
    segs, rest = peel_all(f3[0])
    print("peel 出 %d 段，剩 %d B" % (len(segs), len(rest)))
    for k, s in enumerate(segs):
        print("  段%d  %d B  头 %s" % (k, len(s), s[:12].hex(" ")))

    print("\n=== 每段用两种 G1 走法 ===")
    tot_a = tot_b = 0
    for k, s in enumerate(segs):
        ra, ca, oka = g1(s)
        rb, cb, okb = g1b(s)
        tot_a += len(ra)
        tot_b += len(rb)
        print("  段%d %6dB  G1(payload) %4d 条 走到 %6d %s | G1b(含长度) %4d 条 走到 %6d %s" %
              (k, len(s), len(ra), ca, "OK" if oka else "断", len(rb), cb, "OK" if okb else "断"))
    print("  合计 G1 %d 条 / G1b %d 条" % (tot_a, tot_b))

    # 用最好的那段打印记录
    for k, s in enumerate(segs):
        ra, ca, oka = g1(s)
        if oka and ra:
            print("\n=== 段%d 的 G1 记录（%d 条）前 20 条 ===" % (k, len(ra)))
            lens = collections.Counter(len(r) for r in ra)
            print("  长度分布 top10: %s" % lens.most_common(10))
            for i, r in enumerate(ra[:20]):
                print("  [%2d] %2dB  %s" % (i, len(r), r.hex(" ")))
            break


if __name__ == "__main__":
    main()
