# -*- coding: utf-8 -*-
"""看最长/最复杂的记录，建立字段词表。

已知（pvp_frames.py，段0）：
  记录 = `00 00` 分隔，内容是一条 varint 序列。
  前 30 条里 26 条是 `1 <player> 1 499 0 <seq> 1 64`，seq 严格递增（player1: 3..16，player2: 2..11）
  → 499 = 帧同步事件，seq = 帧号，64 = 尾巴常量
  → **动作一定在别的记录里**（更长的那些）

本脚本：把所有记录按长度降序排，打印最长 40 条，
        统计「除 499 事件外」的记录里出现哪些值 —— 那些值就是动作/按键编码。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def varints(b):
    out = []
    i = 0
    n = len(b)
    while i < n:
        v, s, j = 0, 0, 0
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                break
        out.append(v)
    return out


def split_on_00(vals):
    """按「连续两个 0」切，保留中间内容（去掉尾部 0）。"""
    recs = []
    cur = []
    i = 0
    while i < len(vals):
        if vals[i] == 0 and i + 1 < len(vals) and vals[i + 1] == 0:
            if cur:
                recs.append(cur)
            cur = []
            # 跳过连续的 0
            while i < len(vals) and vals[i] == 0:
                i += 1
        else:
            cur.append(vals[i])
            i += 1
    if cur:
        recs.append(cur)
    return recs


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/pvp1.bin"
    raw = io.open(fp, "rb").read()
    top = parse(raw)[0]
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]
    L, j = rv(f3, 1)
    seg = f3[j:j + L]
    L2, j2 = rv(seg, 1)
    inner = seg[j2:j2 + L2]

    vals = varints(inner)
    recs = split_on_00(vals)
    print("段0 内层 %d B  varint %d  记录 %d" % (len(inner), len(vals), len(recs)))

    by_len = sorted(range(len(recs)), key=lambda k: -len(recs[k]))
    print("\n=== 最长的 24 条记录 ===")
    for k in by_len[:24]:
        print("  %-52s len=%d" % (recs[k], len(recs[k])))

    print("\n=== 长度分布 ===")
    print("  %s" % collections.Counter(len(r) for r in recs).most_common(15))

    # 值词表：排除 499（帧同步）记录
    print("\n=== 所有记录的首个值分布 ===")
    print("  %s" % collections.Counter(r[0] for r in recs).most_common(12))

    print("\n=== 不含 499 的记录（= 真实操作）前 30 条 ===")
    n = 0
    for r in recs:
        if 499 in r:
            continue
        print("  %-52s len=%d" % (r, len(r)))
        n += 1
        if n >= 30:
            break
    print("  不含 499 的记录共 %d / %d" % (sum(1 for r in recs if 499 not in r), len(recs)))

    print("\n=== 不含 499 的记录里所有值的词频 ===")
    c = collections.Counter(v for r in recs if 499 not in r for v in r)
    print("  %s" % c.most_common(30))


if __name__ == "__main__":
    main()
