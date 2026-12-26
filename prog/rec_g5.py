# -*- coding: utf-8 -*-
"""G5 语法（<tag:1><varint>）完整走完 body —— 打印记录原文与长度分布。

已知（rec_grammar.py）：
  G1/G2/G3/G6 全部在中途断，**只有 G5 完整走完 14679 B**，得 1501 条记录。
  tag 分布 `1:1857 / 0:1501 / 2:883 / 243:424 / 64:333 / 3:132 ...`

注意：tag 243=0xF3、64=0x40、126=0x7E 都是 varint 高位字节的表象，
说明「tag」这一层可能只是 varint 的接续，而不是真正字段号。
本脚本要判定：记录边界（tag==0）之间，内容是否呈现「同一组字段反复出现」。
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


def walk(body):
    """按 G5 走，遇到 tag==0 结束一条记录。返回 [(start, end, [(tag,val)...])]。"""
    recs = []
    i = 0
    cur = []
    start = 0
    while i < len(body):
        tag = body[i]
        v, j = rv(body, i + 1)
        if j > len(body):
            break
        cur.append((tag, v))
        i = j
        if tag == 0:
            recs.append((start, i, cur))
            cur = []
            start = i
    if cur:
        recs.append((start, i, cur))
    return recs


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

    recs = walk(body)
    print("G5 记录 %d 条  body %d B  n2=%d  ts=%d" % (len(recs), len(body), n2, len(ts)))

    lens = collections.Counter(e - s for s, e, _ in recs)
    print("\n记录字节长度 top12: %s" % lens.most_common(12))
    print("记录字段个数 top12: %s" % collections.Counter(len(c) for _, _, c in recs).most_common(12))

    print("\n=== 前 20 条记录（tag:val 序列）===")
    for k, (s, e, c) in enumerate(recs[:20]):
        print("  [%2d] %3dB  %s" % (k, e - s, " ".join("%d:%d" % (t, v) for t, v in c)))

    print("\n=== 每条记录里 tag 集合的「签名」分布 ===")
    sig = collections.Counter(tuple(sorted(set(t for t, _ in c))) for _, _, c in recs)
    for s, n in sig.most_common(10):
        print("  %-40s × %d" % (str(s), n))

    print("\n=== tag=1 的 value 分布（前 20）===")
    v1 = collections.Counter(v for _, _, c in recs for t, v in c if t == 1)
    print("  %s" % v1.most_common(20))

    print("\n=== tag=2 的 value 分布（前 20）===")
    v2 = collections.Counter(v for _, _, c in recs for t, v in c if t == 2)
    print("  %s" % v2.most_common(20))


if __name__ == "__main__":
    main()
