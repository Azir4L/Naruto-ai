# -*- coding: utf-8 -*-
"""decode_rec5.py —— 决定性测试：录像的 field1 流是不是「每帧一条动作记录」。

前几轮已确认：
    top.3 有 4 个块，每块 = {1: <字节流>, 2: <varint>, 6: <float32 x N>}
    w5 是时间戳，~15 Hz，块内跨度 40~58 s
    字节流 / 时间戳数 ≈ 16.1~17.1（各块不同 → 变长记录）

本脚本按三种可能的分帧规则切流，看哪种能恰好切出「块 2 那个 varint」条记录：
    规则 A：以 b"\\x00\\x00" 为分隔
    规则 B：以单个 b"\\x00" 为分隔
    规则 C：先 2 字节长度（小端 uint16）

哪种规则切出的条数 == 块 2 的值，哪种就是真的。然后统计「首字节分布」，
若集中在小字母表（十几二十个值），就是动作 id。
"""
import os
import sys
import collections
import struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec3 import raw_parse


def split_on(s, sep):
    parts = s.split(sep)
    return [p for p in parts if p]


def rec_stats(recs, name, expect):
    print("\n  [%s] 切出 %d 条（期望 %s）%s"
          % (name, len(recs), expect, "  ★ 命中" if expect and len(recs) == expect else ""))
    if not recs:
        return None
    lens = collections.Counter(len(r) for r in recs)
    print("     长度分布 top8: %s" % lens.most_common(8))
    firsts = collections.Counter(r[0] for r in recs)
    print("     首字节 %d 种，top12: %s" % (len(firsts), firsts.most_common(12)))
    lasts = collections.Counter(r[-1] for r in recs)
    print("     末字节 %d 种，top8: %s" % (len(lasts), lasts.most_common(8)))
    return len(recs)


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/2026_11_11T16_12_08"
    b = open(p, "rb").read()
    top = raw_parse(b)
    t3 = [v for f, w, v in top if f == 3 and w == 2][0]
    blocks = [v for f, w, v in raw_parse(t3) if f == 1 and w == 2]
    print("[file] %s  块数 %d" % (os.path.basename(p), len(blocks)))

    for bi, blk in enumerate(blocks[:3]):
        sub = raw_parse(blk)
        stream, nstamp, n2 = None, 0, None
        for f, w, v in sub:
            if f == 1 and w == 2:
                stream = v
            elif f == 6 and w == 5:
                nstamp += 1
            elif f == 2 and w == 0:
                n2 = v
        print("\n########## 块 %d  stream=%d  n2=%s  戳=%d ##########"
              % (bi, len(stream), n2, nstamp))
        print("  头 40 字节: %s" % stream[:40].hex())
        print("  尾 40 字节: %s" % stream[-40:].hex())

        # 把 n2 / 戳数 都当候选期望条数
        for expect, label in ((n2, "n2"), (nstamp, "戳数")):
            print("\n  ---- 期望条数 = %s (%s) ----" % (expect, label))
            rec_stats(split_on(stream, b"\x00\x00"), "split \\x00\\x00", expect)
            rec_stats(split_on(stream, b"\x00"), "split \\x00", expect)

        # 规则 C：2 字节小端长度
        i, n, recs = 0, len(stream), []
        while i + 2 <= n:
            L = struct.unpack_from("<H", stream, i)[0]
            if L == 0 or i + 2 + L > n:
                break
            recs.append(stream[i + 2:i + 2 + L])
            i += 2 + L
        print("\n  [uint16 长度前缀] 切出 %d 条，停在 %d/%d，长度 top6 %s"
              % (len(recs), i, n, collections.Counter(len(r) for r in recs).most_common(6)))

        # 直接看 17 字节定长切
        for w in (16, 17, 18):
            recs2 = [stream[k:k + w] for k in range(0, len(stream) - w + 1, w)]
            print("  [定长 %d] %d 条，首字节 %d 种 top6 %s"
                  % (w, len(recs2), len(set(r[0] for r in recs2)),
                     collections.Counter(r[0] for r in recs2).most_common(6)))

    return 0


if __name__ == "__main__":
    sys.exit(main())
