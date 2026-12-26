# -*- coding: utf-8 -*-
"""decode_rec4.py —— 定帧长：找出输入流的重复单元，判断能不能「一帧一条」切分。

已知（decode_rec3）：
    块0: field1=13073 bytes / 765 帧 / 58.55s → 17.09 bytes/帧
    块1: field1=13739 bytes / 825 帧 / 57.06s → 16.65 bytes/帧
    块2: field1=11399 bytes / 707 帧 / 44.78s → 16.12 bytes/帧
    块3: field1=10886 bytes / 640 帧 / 41.56s → 17.01 bytes/帧

若真是「每帧一条」，那么 (长度 / 帧数) 应该接近整数、且各块一致。
实测 16.1~17.1，不是常数 → 说明要么是变长编码，要么帧数不等于 w5 数量。

本脚本做三件事：
  1) 用「重复子串的最小周期」找真正的记录边界（不假设定长）
  2) 试 varint 长度前缀切分（length-delimited），看能否恰好吃完
  3) 若切出定长记录，统计每条里各字节的唯一值个数 → 找「小字母表 = 动作 id」
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv
from decode_rec3 import raw_parse


def smallest_period(s, min_p=2, max_p=64, min_reps=6):
    """找使「s[i] == s[i+p] 的比例」最高的最小周期 p。"""
    best = []
    n = len(s)
    for p in range(min_p, min(max_p, n // min_reps) + 1):
        same = sum(1 for i in range(n - p) if s[i] == s[i + p])
        ratio = same / float(n - p)
        best.append((ratio, p))
    best.sort(reverse=True)
    return best[:6]


def find_motif_gaps(s, motif, maxhit=4000):
    """返回 motif 所有出现位置之间的间隔分布。"""
    pos = []
    i = 0
    while len(pos) < maxhit:
        j = s.find(motif, i)
        if j < 0:
            break
        pos.append(j)
        i = j + 1
    if len(pos) < 3:
        return pos, []
    gaps = [pos[k + 1] - pos[k] for k in range(len(pos) - 1)]
    return pos, gaps


def try_varint_split(s):
    """试 length-delimited：读 varint 长度 L，跳 L 字节，重复。看能否吃完。"""
    i, n, cnt = 0, len(s), 0
    lens = []
    while i < n and cnt < 20000:
        try:
            L, j = rv(s, i)
        except Exception:
            return cnt, len(lens), lens, i, n, "varint fail"
        if L > n or j + L > n:
            return cnt, len(lens), lens, i, n, "L=%d 越界" % L
        lens.append(L)
        i = j + L
        cnt += 1
    return cnt, len(lens), lens, i, n, "ok" if i == n else "剩 %d" % (n - i)


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/2026_11_11T16_12_08"
    b = open(p, "rb").read()
    top = raw_parse(b)
    t3 = [v for f, w, v in top if f == 3 and w == 2][0]
    blocks = [v for f, w, v in raw_parse(t3) if f == 1 and w == 2]
    print("[file] %s  %d 块" % (os.path.basename(p), len(blocks)))

    for bi, blk in enumerate(blocks[:2]):
        sub = raw_parse(blk)
        stream = None
        nstamp = 0
        for f, w, v in sub:
            if f == 1 and w == 2:
                stream = v
            elif f == 6 and w == 5:
                nstamp += 1
        print("\n############ 块 %d ############" % bi)
        print("  stream=%d bytes   戳=%d   比率=%.3f" %
              (len(stream), nstamp, len(stream) / max(1, nstamp)))

        print("  -- 自相关最小周期（前 6）--")
        for ratio, per in smallest_period(stream):
            print("     p=%2d  同字节比例 %.3f  → 估计记录长 %d" % (per, ratio, per))

        # 用流开头 16 字节当 motif
        motif = stream[:16]
        pos, gaps = find_motif_gaps(stream, motif)
        print("  -- motif=%s 出现 %d 次 --" % (motif.hex(), len(pos)))
        if gaps:
            print("     间隔分布 top8: %s" % collections.Counter(gaps).most_common(8))
            print("     间隔 min=%d max=%d mean=%.2f" % (min(gaps), max(gaps), sum(gaps) / len(gaps)))

        # 用更短的 motif（流第 2 字节起 12 字节）
        for mlen in (8, 12, 16, 20):
            m2 = stream[2:2 + mlen]
            pos2, gaps2 = find_motif_gaps(stream, m2)
            if gaps2:
                c = collections.Counter(gaps2)
                print("     motif[2:%d] 出现 %d 次，最常见间隔 %s" %
                      (2 + mlen, len(pos2), c.most_common(4)))

        print("  -- varint 长度前缀切分 --")
        cnt, nlen, lens, i, n, msg = try_varint_split(stream)
        print("     切出 %d 条  %s  停在 %d/%d" % (cnt, msg, i, n))
        print("     长度分布 top10: %s" % collections.Counter(lens).most_common(10))

    return 0


if __name__ == "__main__":
    sys.exit(main())
