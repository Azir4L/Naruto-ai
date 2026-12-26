# -*- coding: utf-8 -*-
"""pvp 记录解析 v3：只看 p∈{1,2} 的严格记录头，把 499 的长 args 全打出来。

pvp_rec2 用 `v[i+1] in 1..8` 当玩家号，会把噪声当记录（2917 条里 29 条 p=3..8）。
这里收紧到 p∈{1,2}，并且只输出「完整 args」——重点是 type 499 里 args 长度 11/10/8
的那批，怀疑里面装的才是真正的按键数据。

用法:
    cd prog
    py -u pvp_rec3.py [文件名]
"""
import collections
import glob
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from pvp_rec2 import peel2, varints  # noqa: E402
from rec_strict import parse  # noqa: E402


def heads_of(v):
    """严格记录头：v[i]==1, v[i+1]∈{1,2}, v[i+2]==1, v[i+3]∈合理 type 范围。"""
    out = []
    n = len(v)
    for i in range(n - 3):
        if v[i] == 1 and v[i + 1] in (1, 2) and v[i + 2] == 1:
            out.append(i)
    return out


def records(v):
    hs = heads_of(v)
    recs = []
    for k, i in enumerate(hs):
        end = hs[k + 1] if k + 1 < len(hs) else len(v)
        ty = v[i + 3]
        args = v[i + 4:end]
        while args and args[-1] == 0:
            args.pop()
        recs.append((v[i + 1], ty, list(args)))
    return recs


def main():
    pat = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/watch1.pvp"
    print("文件: %s\n" % pat)
    raw = io.open(pat, "rb").read()
    top = parse(raw)[0]
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]
    segs = peel2(f3)
    print("段数 %d，各段 body 字节: %s\n" % (len(segs), [len(s) for s in segs]))

    for si, seg in enumerate(segs):
        v = varints(seg)
        recs = records(v)
        ty = collections.Counter(r[1] for r in recs)
        print("=== seg%d  %d B / %d varint / %d rec ===" % (si, len(seg), len(v), len(recs)))
        print("  type: %s" % ty.most_common(12))
        # 499 按 args 长度分组
        by_len = collections.defaultdict(list)
        for p, t, a in recs:
            if t == 499:
                by_len[len(a)].append((p, a))
        for L in sorted(by_len, reverse=True)[:4]:
            print("  499 args 长度 %d × %d，样本:" % (L, len(by_len[L])))
            for p, a in by_len[L][:3]:
                print("     p=%d %s" % (p, a))
        # 非 499 记录全打（除 145）
        others = [(p, t, a) for p, t, a in recs if t not in (499, 145)]
        print("  非 499/145 记录 %d 条:" % len(others))
        for p, t, a in others[:8]:
            print("     p=%d type=%-5d args(%d)=%s" % (p, t, len(a), a[:24]))
        print()


if __name__ == "__main__":
    main()
