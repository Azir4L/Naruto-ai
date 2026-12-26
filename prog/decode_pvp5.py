# -*- coding: utf-8 -*-
"""decode_pvp5.py —— 修正取 body 的方式（上一版把 protobuf tag 当 varint 读了）。

decode_pvp4 的 bug：`rv(sub, 0)` 把子消息的第一个字节 `0a`（= protobuf tag f1/w2）
当成 varint 值 10，于是 body = sub[1:11]，只剩 10 字节 → 「2 条记录」的假象。

正确：每个子消息是 `0a <varint L> <L 字节>`，L 就是真正的帧流长度。
展开后是 `<...>` 的裸流，用 `\\x00\\x00` 切分。
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv
from decode_rec3 import raw_parse


def peel(b, maxdepth=6):
    """一路剥掉「单个 f1/w2 包装」，返回最里层 bytes。"""
    cur = b
    for _ in range(maxdepth):
        try:
            items = raw_parse(cur)
        except Exception:
            return cur
        if len(items) == 1 and items[0][1] == 2:
            cur = items[0][2]
        else:
            return cur
    return cur


def varints_of(rec):
    out, i, n = [], 0, len(rec)
    while i < n:
        try:
            v, j = rv(rec, i)
        except Exception:
            i += 1
            continue
        if j <= i:
            i += 1
            continue
        out.append((i, v))
        i = j
    return out


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/pvp1.bin"
    b = open(p, "rb").read()
    top = raw_parse(b)
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]
    subs = [v for f, w, v in raw_parse(f3) if f == 1 and w == 2]
    print("[file] %s  top.f3=%d 子消息 %d" % (os.path.basename(p), len(f3), len(subs)))

    allrecs = []
    for si, sub in enumerate(subs):
        body = peel(sub)
        recs = [x for x in body.split(b"\x00\x00") if x]
        f0 = collections.Counter(r[0] for r in recs)
        print("\n  子消息 %d: %d B → body %d B → %d 条   首字节 %s"
              % (si, len(sub), len(body), len(recs), f0.most_common(8)))
        print("     body 头 40: %s" % body[:40].hex())
        allrecs.extend(recs)

    print("\n=== 全部 %d 条 ===" % len(allrecs))
    g = collections.defaultdict(list)
    for r in allrecs:
        g[r[0]].append(r)
    for fb in sorted(g, key=lambda k: -len(g[k]))[:8]:
        arr = g[fb]
        print("  首字节 %3d  %4d 条  长度 %s"
              % (fb, len(arr), collections.Counter(len(x) for x in arr).most_common(5)))
        for r in arr[:6]:
            print("       %-3d %-30s varints=%s" % (len(r), r.hex(), varints_of(r)[:6]))

    print("\n=== varint 值分布（动作 id 候选）===")
    vals = collections.Counter()
    for r in allrecs:
        for o, v in varints_of(r):
            vals[v] += 1
    for v, c in vals.most_common(40):
        print("     %6d  ×%5d" % (v, c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
