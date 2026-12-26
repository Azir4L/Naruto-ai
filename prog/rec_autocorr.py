# -*- coding: utf-8 -*-
"""位级自相关：在 bit 流里找帧周期。

先用一条已确认的事实定标：
  ts 相邻差集中在 0.032 s ≈ 31.25 Hz，而 n2/duration ≈ 30 Hz
  → n2 才是真实帧数（30 Hz），ts 是稀疏快照
  → 每帧 ≈ len(body)*8/n2 位

判据：如果流是「定长帧」的位打包，那么在真实帧周期 P 上，
      自相关（同位置 bit 相同的比例）会明显高于 0.5（其他 P 只是 0.5）；
      如果不是位打包（而是变长/压缩），所有 P 都会在 0.5 附近。
"""
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


def bits_of(b):
    out = bytearray(len(b) * 8)
    for i, byte in enumerate(b):
        for k in range(8):
            out[i * 8 + k] = (byte >> k) & 1
    return out


def autocorr(bits, P, limit=None):
    n = len(bits) - P
    if limit:
        n = min(n, limit)
    if n <= 0:
        return 0.0
    same = 0
    for i in range(n):
        if bits[i] == bits[i + P]:
            same += 1
    return same / n


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    body = peel(stream)

    bits = bits_of(body)
    print("body %d B = %d bit  n2=%d  → %.2f bit/帧" % (len(body), len(bits), n2, len(bits) / n2))
    print("（随机噪声的自相关 ≈ 0.50；真实周期会明显更高）\n")

    res = []
    for P in range(30, 130):
        res.append((autocorr(bits, P, limit=200000), P))

    print("=== 自相关最高的 12 个周期 ===")
    for v, P in sorted(res, reverse=True)[:12]:
        print("  P=%3d  bit/帧  %.3f" % (P, v))
    print("\n=== 自相关最低的 5 个周期 ===")
    for v, P in sorted(res)[:5]:
        print("  P=%3d  bit/帧  %.3f" % (P, v))
    print("\n=== 理论候选（len(bits)/n2 = %.2f）附近 ===" % (len(bits) / n2))
    for v, P in res:
        if 55 <= P <= 66:
            print("  P=%3d  %.3f" % (P, v))


if __name__ == "__main__":
    main()
