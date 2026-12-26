# -*- coding: utf-8 -*-
"""decode_pvp2.py —— .pvp 的深层结构：找「帧流」在哪一层。

结论线索（decode_pvp）：
    top.2/w2[5464] 里有两个 f1 子消息：各 {1: 1, 2: 1/2, 3: 4810/8906, 4: <2637 B>, 5: 41925/29477, 6: 16 B}
      · f3 = 4810 / 8906  —— 与 LocalRecord 的「帧数」量级一致（765/825）
      · f4 = 2637 / 2444 B —— 与 LocalRecord 的「字节流」量级一致（13073 B 更大）
      · f6 = 16 B 十六进制 6f304f6441354f65345f547454504234 = 文本 "o0OdA5Oe4_TtTPB4"（玩家名/校验）
    top 里还有更多 f2/w2 —— 一共 16 个 field。

本脚本：
  1) 列出 top 全部 16 个 field 的原始形态
  2) 找所有「f3=整数 + f4=bytes」组合，把它们当作 (帧数, 帧流)
  3) 对每个帧流试「定长 = len/n」并用首字节分布判动作 id
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec3 import raw_parse


def walk_pairs(b, out, depth=0, maxdepth=6):
    """递归找 {3: int, 4: bytes} 这种同层组合。"""
    if depth > maxdepth:
        return
    try:
        items = raw_parse(b)
    except Exception:
        return
    if not items:
        return
    d3, d4 = None, None
    for f, w, v in items:
        if f == 3 and w == 0:
            d3 = v
        elif f == 4 and w == 2:
            d4 = v
    if d3 is not None and d4 is not None and 100 < d3 < 20000 and 200 < len(d4) < 200000:
        out.append((depth, d3, d4))
    for f, w, v in items:
        if w == 2 and len(v) > 8:
            walk_pairs(v, out, depth + 1, maxdepth)


def show_stream(n, s, name):
    print("\n  --- %s  帧数=%d  字节=%d  比率=%.2f ---"
          % (name, n, len(s), len(s) / max(1, n)))
    print("     头 32: %s" % s[:32].hex())
    firsts = collections.Counter(s)
    print("     字节种类 %d，top10: %s" % (len(firsts), firsts.most_common(10)))
    # 定长切，看首字节/末字节的字母表大小
    for w in sorted({int(len(s) / n), int(len(s) / n) + 1}):
        if w < 2:
            continue
        recs = [s[k:k + w] for k in range(0, len(s) - w + 1, w)]
        f0 = collections.Counter(r[0] for r in recs)
        print("     [定长 %d] %d 条  首字节 %d 种 top8 %s"
              % (w, len(recs), len(f0), f0.most_common(8)))
        print("              样本: " + "  ".join(r.hex() for r in recs[:6]))


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/pvp1.bin"
    b = open(p, "rb").read()
    print("[file] %s  %d bytes" % (os.path.basename(p), len(b)))

    top = raw_parse(b)
    print("\n=== top 层 %d 个 field ===" % len(top))
    for f, w, v in top:
        if w == 0:
            print("  f%2d/w0 = %d" % (f, v))
        elif w == 2:
            print("  f%2d/w2 = bytes[%d]  %s" % (f, len(v), v[:24].hex()))
        elif w == 5:
            print("  f%2d/w5 = %s" % (f, v.hex()))
        else:
            print("  f%2d/w%d = %s" % (f, w, v))

    pairs = []
    walk_pairs(b, pairs)
    print("\n=== 找到 %d 个 {f3=帧数, f4=帧流} 组合 ===" % len(pairs))
    for i, (dep, n, s) in enumerate(pairs[:6]):
        show_stream(n, s, "组合 %d (depth %d)" % (i, dep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
