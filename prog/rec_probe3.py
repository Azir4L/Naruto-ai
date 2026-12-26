# -*- coding: utf-8 -*-
"""三个独立检验，判 stream 到底是「压缩」还是「结构化位流」。

检验 A：字节熵。接近 8 bit/byte → 压缩过；3~5 bit → 结构化小整数。
检验 B：n2 与 ts 的关系。n2/duration ≈ 30 Hz（逻辑帧）、ts ≈ 31 Hz（快照）
        → 每帧 len(body)*8/n2 = 60.88 bit，按 61 位/帧 展开看逐位翻转率。
检验 C：重复 motif。若结构规整，最短重复单元会留下明显峰。
"""
import collections
import io
import math
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


def entropy(data):
    c = collections.Counter(data)
    n = len(data)
    h = 0.0
    for v in c.values():
        p = v / n
        h -= p * math.log2(p)
    return h


def bits_of(b):
    out = bytearray(len(b) * 8)
    for i, byte in enumerate(b):
        for k in range(8):
            out[i * 8 + k] = (byte >> k) & 1
    return out


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    body = peel(stream)

    # ---- 检验 A ----
    h8 = entropy(body)
    print("=== 检验 A：字节熵 ===")
    print("  body %d B  熵 %.3f bit/byte  (压缩≈7.5~8, 结构化 3~5, 全零≈0)" % (len(body), h8))
    c = collections.Counter(body)
    print("  最常见 8 个字节: %s" % c.most_common(8))

    # ---- 检验 B ----
    bits = bits_of(body)
    per = len(bits) / n2
    print("\n=== 检验 B：按 %.2f bit/帧 展开 ===" % per)
    for W in (60, 61, 62):
        flips = []
        for k in range(W):
            prev = bits[k]
            f = 0
            tot = 0
            for fr in range(1, n2):
                idx = fr * W + k
                if idx >= len(bits):
                    break
                tot += 1
                if bits[idx] != prev:
                    f += 1
                prev = bits[idx]
            if tot:
                flips.append((f / tot, k))
        lo = sorted(flips)[:6]
        hi = sorted(flips)[-3:]
        print("  W=%d  最低翻转 %s   最高翻转 %s" %
              (W, ["%d:%.2f" % (k, v) for v, k in lo], ["%d:%.2f" % (k, v) for v, k in hi]))

    # ---- 检验 C ----
    print("\n=== 检验 C：最短重复 motif（2~6 字节）出现次数 ===")
    for L in (2, 3, 4):
        seen = collections.Counter()
        for i in range(len(body) - L + 1):
            seen[bytes(body[i:i + L])] += 1
        top = seen.most_common(4)
        print("  L=%d  最多重复: %s" % (L, [(v.hex(), n) for v, n in top]))


if __name__ == "__main__":
    main()
