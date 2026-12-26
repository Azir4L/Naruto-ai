# -*- coding: utf-8 -*-
"""按 01 f3 03 起点 + 01 40 00 终点切记录，打印「中间部分」的完整结构。

已知：`01f303` 571 次、`01f30301` 312 次、`010000` 1276 次 —— 说明
记录里有大量 `01 xx` 和 `00` 交替，是「tag + 小 varint」的 protobuf 风格。

目标：确认每条记录的字段构成 `<01 f3 03> <中间> <01 40 00>`，
      并把中间部分按 protobuf 解，看能否还原出「玩家 / 动作 id / 参数」。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel

MARK_A = b"\x01\xf3\x03"
MARK_B = b"\x01\x40\x00"


def split_records(body):
    out = []
    i = 0
    n = len(body)
    while i < n:
        a = body.find(MARK_A, i)
        if a < 0:
            break
        b = body.find(MARK_B, a + len(MARK_A))
        if b < 0:
            break
        out.append(body[a:b + len(MARK_B)])
        i = b + len(MARK_B)
    return out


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


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    body = peel(stream)

    recs = split_records(body)
    print("切出 %d 条记录  body %d B" % (len(recs), len(body)))
    lens = collections.Counter(len(r) for r in recs)
    print("长度分布 top10: %s" % lens.most_common(10))

    print("\n=== 最短 5 条 + 最长 3 条 全文 hex ===")
    for r in sorted(recs, key=len)[:5]:
        print("  len=%3d  %s" % (len(r), r.hex(" ")))
    for r in sorted(recs, key=len)[-3:]:
        print("  len=%3d  %s ..." % (len(r), r[:60].hex(" ")))

    print("\n=== 把每条记录「去掉首尾标记」后当 protobuf 解 ===")
    ok = 0
    bad = 0
    fields = collections.Counter()
    for r in recs:
        inner = r[len(MARK_A):-len(MARK_B)]
        if not inner:
            ok += 1
            continue
        items = parse_loose(inner)
        if items:
            ok += 1
            for f, w, v in items:
                fields[(f, w)] += 1
        else:
            bad += 1
    print("  能解出字段的记录 %d / 不能 %d" % (ok, bad))
    print("  字段分布 top12: %s" % fields.most_common(12))

    print("\n=== 中间部分前 12 条（全长 hex，最多 60 B）===")
    for r in recs[:12]:
        inner = r[len(MARK_A):-len(MARK_B)]
        print("  %-60s  inner=%d" % (inner[:60].hex(" "), len(inner)))


if __name__ == "__main__":
    main()
