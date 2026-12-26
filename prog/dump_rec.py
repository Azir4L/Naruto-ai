# -*- coding: utf-8 -*-
"""看单文件的记录形态：逐条 dump + 找列对齐。

已确认的事实（第二十一章草稿）：
  * LocalRecord 的 top.3 含 3~5 个块，每块 = {1: stream, 2: n, 6: float32 时间戳}
  * stream 用 `\\x00\\x00` 切能切出与时间戳同量级的条数
  * 63 个文件共 159252 条记录 / 181948 个时间戳

未知：
  * 记录是定长还是变长？（pvp 里 7/9/15/9/7 字节，明显变长）
  * 第一条会变的字节是「玩家」还是「记录类型」？
  * 动作 id 在哪一列？

本脚本对单个文件 dump 前 48 条，并按「同长度」分组看每个字节位置的取值集合，
用「哪一列只有 1/2 两个值」来判定玩家列，用「哪一列取值多且小」来判定动作列。
"""
import io
import os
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


def parse(b):
    out = []
    i = 0
    while i < len(b):
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if w == 0:
            v, i = rv(b, i)
            out.append((f, 0, v))
        elif w == 2:
            L, i = rv(b, i)
            if i + L > len(b):
                out.append((f, 2, b[i:]))
                break
            out.append((f, 2, b[i:i + L]))
            i += L
        elif w == 5:
            out.append((f, 5, b[i:i + 4]))
            i += 4
        elif w == 1:
            out.append((f, 1, b[i:i + 8]))
            i += 8
        else:
            break
    return out


def peel(b):
    while len(b) >= 2 and b[0] == 0x0A:
        L, i = rv(b, 1)
        if i + L != len(b):
            break
        b = b[i:]
    return b


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    top = parse(raw)
    blk = [v for f, w, v in top if f == 3][0]
    inner = parse(blk)
    subs = [v for f, w, v in inner if f == 1 and w == 2]
    print("文件 %s  %d B  块 %d" % (os.path.basename(fp), len(raw), len(subs)))

    it = parse(subs[0])
    stream = b""
    n2 = 0
    for f, w, v in it:
        if f == 1 and w == 2 and not stream:
            stream = v
        elif f == 2 and w == 0:
            n2 = v
    body = peel(stream)
    recs = [p for p in body.split(b"\x00\x00") if p]
    print("块0: stream %d B  n2=%d  记录 %d 条\n" % (len(stream), n2, len(recs)))

    print("=== 前 48 条 ===")
    for i, r in enumerate(recs[:48]):
        print("%3d  len=%2d  %s" % (i, len(r), r.hex(" ")))

    print("\n=== 长度分布 ===")
    lens = collections.Counter(len(r) for r in recs)
    print(sorted(lens.items())[:16])
    print("最长 %d 条长度 %d" % (max(lens.items(), key=lambda kv: kv[1])))

    print("\n=== 按长度分组，看每个字节位置的取值集合 ===")
    by_len = collections.defaultdict(list)
    for r in recs:
        by_len[len(r)].append(r)
    for L in sorted(by_len, key=lambda x: -len(by_len[x]))[:4]:
        grp = by_len[L]
        print("\n--- len=%d  n=%d ---" % (L, len(grp)))
        for pos in range(min(L, 10)):
            vals = collections.Counter(r[pos] for r in grp)
            top = vals.most_common(5)
            print("  pos %d: 唯一值 %3d  top %s" % (pos, len(vals), top))


if __name__ == "__main__":
    main()
