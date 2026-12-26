# -*- coding: utf-8 -*-
"""decode_pvp4.py —— 决定性验证：录像里的记录是不是「按玩家分组的逐帧动作」。

已知（decode_pvp3）：
    .pvp top.f3 = 70545 B，含 6 个 f1/w2 子消息（20781/18434/7682/14508/7442/1678）
    split(b"\\x00\\x00") 得 1990 条，首字节 top = 1(1351) 2(226) 0(23) 3(16)
    → 1 和 2 占 79%，非常像「玩家 1 / 玩家 2」

判据：
  A) 若首字节 = 玩家 id，那么同一玩家的记录长度分布应该稳定（同一批动作类型）
  B) 记录里的 varint 值应该落在一个小集合（动作/skill id 表）
  C) 若能在时间戳（f6/w5）与记录之间建立单调对应，就说明是逐帧的
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv
from decode_rec3 import raw_parse


def varints_of(rec):
    """把记录里能读出的 varint 都列出来（跳过读不动的部分）。"""
    out, i, n = [], 0, len(rec)
    while i < n:
        try:
            v, j = rv(rec, i)
        except Exception:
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
    print("[file] %s  top.f3=%d B  子消息 %d 个" % (os.path.basename(p), len(f3), len(subs)))

    # 每个子消息单独切，看首字节分布是否一致（同一玩家的多场）
    allrecs = []
    for si, sub in enumerate(subs):
        # 去掉开头的 varint 前缀
        try:
            L, j = rv(sub, 0)
        except Exception:
            j = 0
        body = sub[j:j + L] if L and j + L <= len(sub) else sub
        recs = [x for x in body.split(b"\x00\x00") if x]
        f0 = collections.Counter(r[0] for r in recs)
        print("\n  子消息 %d: %d B → body %d B → %d 条   首字节 %s"
              % (si, len(sub), len(body), len(recs), f0.most_common(6)))
        allrecs.extend(recs)

    print("\n=== 全部 %d 条，按首字节分组 ===" % len(allrecs))
    g = collections.defaultdict(list)
    for r in allrecs:
        g[r[0]].append(r)
    for fb in sorted(g, key=lambda k: -len(g[k]))[:6]:
        arr = g[fb]
        lens = collections.Counter(len(x) for x in arr)
        print("  首字节 %3d  %4d 条  长度 %s" % (fb, len(arr), lens.most_common(5)))
        for r in arr[:5]:
            vs = varints_of(r)
            print("       %-3d %-28s varints=%s" % (len(r), r.hex(),
                                                    [(o, v) for o, v in vs][:6]))

    print("\n=== 所有记录里的 varint 值分布（找动作 id 表）===")
    vals = collections.Counter()
    for r in allrecs:
        for o, v in varints_of(r):
            vals[v] += 1
    print("  共 %d 种值，出现 >=10 次的 %d 种：" % (len(vals), sum(1 for v, c in vals.items() if c >= 10)))
    for v, c in vals.most_common(30):
        print("     %5d  ×%4d" % (v, c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
