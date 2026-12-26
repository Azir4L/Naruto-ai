# -*- coding: utf-8 -*-
"""最终假设：stream 是**纯 varint 序列**（无 tag、无长度前缀）。

依据：
  * 字节熵 4.264 bit/byte（不是压缩，是结构化小整数）
  * 0x01/0x00 占 47%，0xF3 0x03 是 varint 499、0x90 0x01 是 varint 144
  * G1/G2/G3/G6 全部中途断；G5 能走完但只是「把 varint 流在遇到 0 值时切段」
  * 定长切的每一列都是 0/1/2/3 同分布（没有列结构）

判据：如果真是纯 varint 流，
  (a) 整条流应该能被完整解完（无剩余字节）
  (b) 值的分布应该高度集中在 0..200（动作 id / 参数）
  (c) 序列长度 = varint 个数，应该能整除或接近某个自然数（如 n2、帧数）
  (d) 应该能看到周期性的 `<player><act><arg>` 三元组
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
        v, j = 0, 0
        s = 0
        start = i
        ok = False
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                ok = True
                break
        if not ok:
            return out, start, False
        out.append(v)
    return out, i, True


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

    vals, pos, ok = varints(body)
    print("body %d B → varint %d 个  完整解完=%s  停在 %d" % (len(body), len(vals), ok, pos))
    print("n2=%d  ts=%d" % (n2, len(ts)))
    if vals:
        print("varint 个数 / n2 = %.3f" % (len(vals) / n2))
        print("varint 个数 / ts = %.3f" % (len(vals) / max(1, len(ts))))

    c = collections.Counter(vals)
    print("\n=== 值分布 top 20 ===")
    print("  %s" % c.most_common(20))
    print("  唯一值 %d 个  min=%d  max=%d" % (len(c), min(vals), max(vals)))

    print("\n=== 前 60 个 varint ===")
    print("  %s" % vals[:60])

    print("\n=== 找重复的三元组模式（player, act, arg）===")
    tri = collections.Counter(tuple(vals[i:i + 3]) for i in range(0, min(len(vals) - 2, 3000)))
    print("  %s" % tri.most_common(10))

    print("\n=== 找「值 == 0 或 1」的位置间隔分布 ===")
    zpos = [i for i, v in enumerate(vals) if v in (0, 1)]
    gaps = collections.Counter(b - a for a, b in zip(zpos, zpos[1:]))
    print("  %s" % gaps.most_common(10))


if __name__ == "__main__":
    main()
