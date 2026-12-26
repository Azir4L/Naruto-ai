# -*- coding: utf-8 -*-
"""递归剥 `0a <varint len>` 直到内容不再以 0x0a 开头，看真正的记录起点在哪。

已知：`.pvp` 的 top.f3 里是 6 段，每段自己又是 `0a <varint len>`：
  段0  头 `0a a9 a2 01` → len = 41|(34<<7)|(1<<14) = 20777，正好占满 20781 → 又是整段包一层
  段1  头 `0a fe 8f 01` → len = 126|(15<<7)|(1<<14) = 18430，段长 18434 → 同样

所以这是「一层套一层」的嵌套，必须递归剥到底。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def peel_deep(b, max_depth=12):
    """反复剥 `0a <L>` 单层包装，返回 (最终内容, 层数, 每层长度)。"""
    lens = []
    d = 0
    while d < max_depth and len(b) >= 2 and b[0] == 0x0A:
        L, j = rv(b, 1)
        if L <= 0 or j + L != len(b):
            break
        lens.append(L)
        b = b[j:]
        d += 1
    return b, d, lens


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/pvp1.bin"
    raw = io.open(fp, "rb").read()
    top = parse(raw)[0]
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]

    # 先取 6 段
    segs = []
    i = 0
    while i < len(f3) and f3[i] == 0x0A:
        L, j = rv(f3, i + 1)
        segs.append(f3[j:j + L])
        i = j + L
    print("文件 %d B  f3 %d B  切出 %d 段\n" % (len(raw), len(f3), len(segs)))

    for k, s in enumerate(segs):
        inner, depth, lens = peel_deep(s)
        print("段%d  %6dB  剥 %d 层 %s" % (k, len(s), depth, lens))
        print("      最终 %6dB  头 32: %s" % (len(inner), inner[:32].hex(" ")))

    # 用第 0 段深入
    inner, depth, lens = peel_deep(segs[0])
    print("\n=== 段0 剥到底后（%d B）前 240 字节 hex ===" % len(inner))
    h = inner[:240]
    for off in range(0, len(h), 24):
        print("  %04d  %s" % (off, h[off:off + 24].hex(" ")))

    # 剥到底后它还像什么？试 `<len:1><payload>` 与纯 varint
    print("\n=== 剥到底后按 G1（<len:1><payload>）走 ===")
    i = 0
    n = 0
    while i < len(inner):
        L = inner[i]
        if L == 0 or i + 1 + L > len(inner):
            break
        i += 1 + L
        n += 1
    print("  记录 %d 条  走到 %d / %d  %s" % (n, i, len(inner), "★完整" if i == len(inner) else "断"))

    print("\n=== 剥到底后按纯 varint 走 ===")
    vals = []
    i = 0
    while i < len(inner):
        v, s2, j = 0, 0, 0
        while i < len(inner) and j < 10:
            c = inner[i]
            i += 1
            v |= (c & 0x7F) << s2
            s2 += 7
            j += 1
            if not (c & 0x80):
                break
        vals.append(v)
    print("  varint %d 个  前 48: %s" % (len(vals), vals[:48]))


if __name__ == "__main__":
    main()
