# -*- coding: utf-8 -*-
"""把整块 body 当 protobuf 解一遍，看字段分布 —— 之前只解了外层，内层从没直接解过。

之前用 `f3 03 ... 01 40` 当分隔符（569 条），但 n2=1929、ts=869 都对不上。
更可能的解释：body 本身就是 protobuf，只是 tag 是小值（field 1..4, wire 0），
所以肉眼看去像「0/1/2/3 密集」。

判据：如果 body 是 protobuf，那么「完整解析到底」应该剩 0 字节；
且每个 f1/w2 的 payload 长度应该合理（几百字节级），
而 f=6/w5 的 float32 应该落在时间戳区间内。
"""
import io
import os
import struct
import sys
import collections

sys.path.insert(0, os.path.abspath("."))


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


def parse(b, depth=0):
    """严格 protobuf 解析，返回 (items, consumed)。"""
    out = []
    i = 0
    while i < len(b):
        start = i
        try:
            tag, i = rv(b, i)
        except Exception:
            return out, start
        f, w = tag >> 3, tag & 7
        if f == 0:
            return out, start          # field 0 非法 → 停
        if w == 0:
            try:
                v, i = rv(b, i)
            except Exception:
                return out, start
            out.append((f, 0, v))
        elif w == 2:
            try:
                L, i = rv(b, i)
            except Exception:
                return out, start
            if L > len(b) - i:
                return out, start
            out.append((f, 2, b[i:i + L]))
            i += L
        elif w == 5:
            if i + 4 > len(b):
                return out, start
            out.append((f, 5, b[i:i + 4]))
            i += 4
        elif w == 1:
            if i + 8 > len(b):
                return out, start
            out.append((f, 1, b[i:i + 8]))
            i += 8
        else:
            return out, start          # wire 3/4/6/7 非法
    return out, i


def peel(b):
    while len(b) >= 2 and b[0] == 0x0A:
        L, i = rv(b, 1)
        if i + L != len(b):
            break
        b = b[i:]
    return b


def parse_loose(b):
    """宽松 wire 解析：遇到 f==0 也继续往下走（只在非法 wire 或越界时停）。

    和 parse() 的唯一区别是不过滤 f==0，因为块内 body 里的 0x00 字节
    会被误读成 field 0，严格模式会立刻停，导致取不到 f1/w2/f2/f6。
    """
    out = []
    i = 0
    while i < len(b):
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if w == 0:
            try:
                v, i = rv(b, i)
            except Exception:
                break
            out.append((f, 0, v))
        elif w == 2:
            try:
                L, i = rv(b, i)
            except Exception:
                break
            if L > len(b) - i:
                break
            out.append((f, 2, b[i:i + L]))
            i += L
        elif w == 5:
            if i + 4 > len(b):
                break
            out.append((f, 5, b[i:i + 4]))
            i += 4
        elif w == 1:
            if i + 8 > len(b):
                break
            out.append((f, 1, b[i:i + 8]))
            i += 8
        else:
            break
    return out


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()

    # ★ 关键：外层用严格 parse 逐层剥到「块」，块内取 stream/n2/ts 必须用
    #   「宽松 parse」——因为块内 body 里有 f==0 的字节，严格模式会在那里提前停，
    #   导致 f1/w2 取不到（本轮踩的坑）。
    # ★ 另一个坑：本文件的 parse() 返回 (items, consumed) 二元组，
    #   不能照抄 rec_fixed.py 里 parse() 只返回 items 的写法（`[0][2]` 语义会变）。
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    ts = [struct.unpack("<f", v)[0] for f, w, v in it if f == 6 and w == 5]
    body = peel(stream)

    items, consumed = parse(body)
    print("body %d B  完整解析消耗 %d B  剩 %d B  项数 %d" % (len(body), consumed, len(body) - consumed, len(items)))
    c = collections.Counter((f, w) for f, w, v in items)
    print("\n=== 字段分布 ===")
    for (f, w), n in sorted(c.items()):
        vals = [v for f2, w2, v in items if f2 == f and w2 == w]
        if isinstance(vals[0], int):
            print("  f%d w%d × %4d   varint min=%s max=%s" % (f, w, n, min(vals), max(vals)))
        else:
            L = [len(v) for v in vals]
            print("  f%d w%d × %4d   bytes min=%s max=%s" % (f, w, n, min(L), max(L)))

    print("\n=== 前 40 项 ===")
    for f, w, v in items[:40]:
        if w == 2:
            print("  f%d w2 len=%3d  %s" % (f, len(v), v[:20].hex(" ")))
        elif w == 5:
            print("  f%d w5 float=%.3f" % (f, struct.unpack("<f", v)[0]))
        else:
            print("  f%d w%d = %s" % (f, w, v))

    print("\nn2=%d  ts=%d  body=%d B" % (n2, len(ts), len(body)))


if __name__ == "__main__":
    main()
