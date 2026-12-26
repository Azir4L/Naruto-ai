# -*- coding: utf-8 -*-
"""decode_rec3.py —— 修 decode_rec2 的「同字段号重复被覆盖」bug，并定位逐帧输入。

decode_rec2 的输出是空的，根因有两条：
  1) `parse()` 对重复出现的同一字段号会连续 append，但我在 decode_rec2 里
     对 `top.3` 又调了一次 `parse()` —— 而它已经是 ("msg", items) 元组，
     再 parse 会把元组当 bytes → 全空。
  2) `top.3` 的内部长这样（decode_rec 第一层的 dump）：
        3: msg { 1: msg {...}, 1: msg {...}, ... }
     也就是**同一个字段号 1 重复 N 次**，每次是一个「回合/片段」。
     必须按「同号多次」处理，不能用 dict。

本脚本：
  * 直接对 top.3 的字节重新解析（取原始 bytes，不走 tuple）
  * 列出每个 top.3.1 块的 field1 长度 / field2 / w5 戳数量
  * 把 w5 按 float 解出来看是不是递增时间戳 → 若是，就能算帧率
  * 把 field1 的字节流做周期分析，判断是否「每帧定长一条」
"""
import os
import sys
import struct
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv


def raw_parse(b, maxitems=100000):
    """不做子消息判定的纯 wire 解析：wire2 一律返回 bytes。"""
    out = []
    i, n = 0, len(b)
    while i < n and len(out) < maxitems:
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if f == 0:
            break
        if w == 0:
            v, i = rv(b, i)
            out.append((f, 0, v))
        elif w == 1:
            out.append((f, 1, b[i:i + 8])); i += 8
        elif w == 2:
            ln, i = rv(b, i)
            if i + ln > n:
                out.append((f, 2, b[i:])); i = n; break
            out.append((f, 2, b[i:i + ln])); i += ln
        elif w == 5:
            out.append((f, 5, b[i:i + 4])); i += 4
        else:
            break
    return out


def f32(b4):
    return struct.unpack("<f", b4)[0]


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/2026_11_11T16_12_08"
    b = open(p, "rb").read()
    top = raw_parse(b)
    print("[file] %s %d bytes  top 字段 %d 个" % (os.path.basename(p), len(b), len(top)))
    print("[top] 字段号分布: %s" % collections.Counter(f for f, _w, _v in top).most_common())

    t3 = [v for f, w, v in top if f == 3 and w == 2]
    if not t3:
        print("[!] 无 top.3"); return 1
    inner = raw_parse(t3[0])
    print("\n=== top.3 字段号分布: %s ===" % collections.Counter(f for f, _w, _v in inner).most_common())

    blocks = [(f, w, v) for f, w, v in inner if f == 1 and w == 2]
    print("=== top.3 里 f=1 的块数 = %d ===" % len(blocks))

    all_rows = []
    for bi, (_f, _w, blk) in enumerate(blocks):
        sub = raw_parse(blk)
        s_len = n2 = None
        stamps = []
        others = collections.Counter()
        for f, w, v in sub:
            if f == 1 and w == 2:
                s_len = len(v)
            elif f == 2 and w == 0:
                n2 = v
            elif f == 6 and w == 5:
                stamps.append(f32(v))
            else:
                others[(f, w)] += 1
        all_rows.append((bi, s_len, n2, len(stamps), dict(others)))
        if bi < 6:
            print("\n--- 块 %d ---  sub 字段分布 %s" % (bi, collections.Counter((f, w) for f, w, _v in sub).most_common()))
            print("   field1(len) = %s   field2 = %s   w5 戳数 = %d" % (s_len, n2, len(stamps)))
            if len(stamps) >= 3:
                d = [round(stamps[i + 1] - stamps[i], 5) for i in range(min(10, len(stamps) - 1))]
                print("   前5值 = %s" % [round(x, 4) for x in stamps[:5]])
                print("   相邻差 = %s" % d)
                span = stamps[-1] - stamps[0]
                print("   跨度 %.4f s  条数 %d  → %.1f Hz" % (span, len(stamps), (len(stamps) - 1) / max(1e-9, span)))

    print("\n=== 全部块 (块, field1长度, field2, 戳数, 其它字段) ===")
    for r in all_rows[:30]:
        print("   块%2d len=%-7s n2=%-6s 戳=%-5s %s" % r)
    if len(all_rows) > 30:
        print("   ... 共 %d 块" % len(all_rows))

    # 第一块的 field1 字节流做周期分析
    for f, w, v in raw_parse(blocks[0][2]) if blocks else []:
        if f == 1 and w == 2:
            s = v
            print("\n=== 块0 field1 字节流 %d bytes ===" % len(s))
            print("  前64: %s" % s[:64].hex())
            print("  最常见字节: %s" % collections.Counter(s).most_common(10))
            for per in (4, 5, 6, 7, 8, 9, 10, 12, 16, 20):
                if len(s) >= per * 6:
                    cols = [s[i::per] for i in range(per)]
                    uniq = [len(set(c)) for c in cols]
                    # 若某列几乎恒定，说明 per 是对的
                    best = max(uniq)
                    print("  周期 %2d: 各列唯一值 %s  max=%d" % (per, uniq, best))
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
