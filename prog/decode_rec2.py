# -*- coding: utf-8 -*-
"""decode_rec2.py —— 深挖录像结构：确认「逐帧输入」在哪、怎么编码。

第一层已经看到（`decode_rec.py`）：
    top.2 = bytes[12240]        元数据（含中文玩家名）
    top.3 = msg { 1: msg { 1: bytes[13073], 2: varint, 6: w5 x N }, ... }
    top.4 = bytes[82]
    top.9 = bytes[9]

`top.3.1.6` 是大量 fixed32，按小端 float 解出来像「递增的时间戳」；
`top.3.1.1` 是 13 KB 的字节流，开头 `00 00 05 01 01 91 01 00 64 02 01 f3 03 ...`，
密度和形态都像**每帧的输入指令序列**。

本脚本回答三个问题：
  Q1 top.3.1.1 的长度分布 / 是否存在「固定条长」的重复模式
  Q2 那些 w5 是不是时间戳（相邻差是否均匀、是否对齐某个帧率）
  Q3 能不能把 top.3.1.1 切成「每帧一条」，并验证每条的第一个字节像不像动作 id
"""
import os
import sys
import struct
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv, parse


def f32(b4):
    return struct.unpack("<f", b4)[0]


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/2026_11_11T16_12_08"
    b = open(p, "rb").read()
    top = parse(b, 0, 3, 64)
    print("[file] %s %d bytes  顶层字段 %d 个" % (os.path.basename(p), len(b), len(top)))

    # ---- 元数据：top.2 ----
    for f, w, v in top:
        if f == 2 and w == 2:
            sub = v[1] if isinstance(v, tuple) else v
            print("\n=== top.2 元数据 %d bytes ===" % len(sub))
            inner = parse(sub, 1, 4, 40)
            for ff, ww, vv in inner[:14]:
                if ww == 2 and isinstance(vv, tuple):
                    print("   %d: msg(%d 项)" % (ff, len(vv[1])))
                elif ww == 2:
                    s = ""
                    try:
                        s = " str=%r" % vv.decode("utf-8")
                    except Exception:
                        s = " " + vv[:20].hex()
                    print("   %d: bytes[%d]%s" % (ff, len(vv), s))
                elif ww == 0:
                    print("   %d: varint %d" % (ff, vv))
                else:
                    print("   %d: w%d %s" % (ff, ww, vv.hex()))

    # ---- top.3 结构 ----
    by_field = collections.defaultdict(list)
    for f, w, v in top:
        if f == 3 and w == 2:
            sub = v[1] if isinstance(v, tuple) else v
            by_field[f].append(sub)
    if not by_field[3]:
        print("\n[!] top.3 缺失")
        return 1
    t3 = parse(by_field[3][0], 1, 4, 200)
    print("\n=== top.3 直接子字段 ===")
    for f, w, v in t3:
        if w == 2:
            sub = v[1] if isinstance(v, tuple) else v
            print("   %d: %s len=%d" % (f, "msg" if isinstance(v, tuple) else "bytes", len(sub)))
        else:
            print("   %d: w%d %r" % (f, w, v))

    # 取 top.3.1（"帧块"？）
    blocks = []
    for f, w, v in t3:
        if f == 1 and w == 2 and isinstance(v, tuple):
            blocks.append(v[1])
    print("\n=== top.3.1 块数 = %d ===" % len(blocks))

    for bi, blk in enumerate(blocks[:6]):
        n1 = None
        stream = None
        stamps = []
        n2 = None
        for f, w, v in blk:
            if f == 1 and w == 2:
                stream = v[1] if isinstance(v, tuple) else v
            elif f == 2 and w == 0:
                n2 = v
            elif f == 6 and w == 5:
                stamps.append(f32(v))
        print("\n--- 块 %d ---" % bi)
        print("   field1 长度 = %s" % (len(stream) if stream is not None else None))
        print("   field2 varint = %s" % n2)
        print("   field6 w5 个数 = %d" % len(stamps))
        if len(stamps) >= 3:
            d = [round(stamps[i + 1] - stamps[i], 4) for i in range(min(8, len(stamps) - 1))]
            print("   前几个值 = %s" % [round(x, 3) for x in stamps[:5]])
            print("   相邻差 = %s" % d)
            print("   总跨度 = %.3f  均值差 = %.4f  → 推断帧率 %.1f Hz"
                  % (stamps[-1] - stamps[0], (stamps[-1] - stamps[0]) / max(1, len(stamps) - 1),
                     (len(stamps) - 1) / max(1e-9, stamps[-1] - stamps[0])))
        if stream:
            print("   流前 48 字节 = %s" % stream[:48].hex())
            # 字节频率
            c = collections.Counter(stream)
            print("   最常见字节 = %s" % c.most_common(8))
            # 找「重复的最小周期」
            for per in (4, 5, 6, 7, 8, 12, 16):
                if len(stream) >= per * 8 and len(stream) % per == 0:
                    cols = [stream[i::per] for i in range(per)]
                    uniq = [len(set(col)) for col in cols]
                    print("   周期 %2d：各列唯一值 %s" % (per, uniq))

    # 检查所有块的 field2 是否与 field1 长度相关
    print("\n=== 所有块的 (field1长度, field2, 戳数) ===")
    rows = []
    for bi, blk in enumerate(blocks):
        s_len = s_n2 = s_cnt = None
        for f, w, v in blk:
            if f == 1 and w == 2:
                s_len = len(v[1] if isinstance(v, tuple) else v)
            elif f == 2 and w == 0:
                s_n2 = v
            elif f == 6 and w == 5:
                s_cnt = (s_cnt or 0) + 1
        rows.append((bi, s_len, s_n2, s_cnt))
    for r in rows[:24]:
        print("   块%2d  len=%-6s n2=%-6s 戳=%-5s" % r)
    if len(rows) > 24:
        print("   ... 共 %d 块" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
