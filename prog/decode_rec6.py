# -*- coding: utf-8 -*-
"""decode_rec6.py —— 直接把 `\\x00\\x00` 切出来的记录摆出来看，判断格式。

已知最硬的两个事实：
    split(b"\\x00\\x00") 在块0 切出 689 条，首字节只有 15 种，top = 1(331) 2(220) 5(35) 4(30) 3(29)
    帧数（时间戳数）765，689/765 = 0.90；块1 742/825 = 0.90 —— **两块的比值一样**

「首字节只有十几种」是动作 id 的最强证据（游戏的动作也就十几种）。
本脚本把记录原文摆出来，看能不能一眼看出 `<opcode><args...>` 的结构。
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec3 import raw_parse


def get_blocks(path):
    b = open(path, "rb").read()
    top = raw_parse(b)
    t3 = [v for f, w, v in top if f == 3 and w == 2][0]
    return [v for f, w, v in raw_parse(t3) if f == 1 and w == 2]


def show(stream, name, limit=70):
    recs = [p for p in stream.split(b"\x00\x00") if p]
    print("\n===== %s  %d 条 =====" % (name, len(recs)))
    # 按首字节分组，每组给 3 个样本
    g = collections.defaultdict(list)
    for r in recs:
        g[r[0]].append(r)
    for fb in sorted(g, key=lambda k: -len(g[k]))[:8]:
        arr = g[fb]
        lens = collections.Counter(len(x) for x in arr)
        print("  首字节 %3d  共 %4d 条  长度分布 %s" % (fb, len(arr), lens.most_common(4)))
        for r in arr[:4]:
            print("        %-3d %s" % (len(r), r.hex()))

    print("\n  ---- 前 %d 条连排（用 | 分隔）----" % limit)
    line = []
    for i, r in enumerate(recs[:limit]):
        line.append(r.hex())
    for k in range(0, len(line), 10):
        print("    %3d: %s" % (k, "  ".join(line[k:k + 10])))


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/2026_11_11T16_12_08"
    blocks = get_blocks(p)
    print("[file] %s  %d 块" % (os.path.basename(p), len(blocks)))
    for bi in range(min(2, len(blocks))):
        sub = raw_parse(blocks[bi])
        stream = [v for f, w, v in sub if f == 1 and w == 2][0]
        show(stream, "块 %d" % bi)
    return 0


if __name__ == "__main__":
    sys.exit(main())
