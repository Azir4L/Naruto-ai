# -*- coding: utf-8 -*-
"""decode_pvp.py —— 解析 .pvp 录像（真人对战），对比 LocalRecord。

两者头部不同：
    LocalRecord  0000 0501 0191 0100 6402 ...（首字节 0x00 0x00 → 像裸流）
    .pvp         0800 12d8 2a0a d32a 0a02 0800 12ed 1408 01...

`.pvp` 的头 `08 00  12 d8 2a` 是标准 protobuf（f1/w0 = 0，f2/w2 长度 0x2ad8 = 10968）。
本脚本对 .pvp 走 wire-format 递归，看结构是否和 LocalRecord 同源。
"""
import os
import sys
import collections
import struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv
from decode_rec3 import raw_parse


def dump(b, depth=0, maxdepth=4, tag="top"):
    """递归打印 wire 结构（wire2 里若像 protobuf 就继续下钻）。"""
    ind = "  " * depth
    if depth > maxdepth:
        print("%s%s: <depth stop %d bytes>" % (ind, tag, len(b)))
        return
    try:
        items = raw_parse(b)
    except Exception as e:
        print("%s%s: <parse fail %s> %d bytes" % (ind, tag, e, len(b)))
        return
    if not items:
        print("%s%s: <empty or not protobuf> %d bytes  %s"
              % (ind, tag, len(b), b[:24].hex()))
        return
    print("%s%s: %d fields, %d bytes" % (ind, tag, len(items), len(b)))
    for f, w, v in items:
        if w == 0:
            print("%s  f%d/w0 = %d" % (ind, f, v))
        elif w == 5:
            print("%s  f%d/w5 = %s (float %s)"
                  % (ind, f, v.hex(), struct.unpack("<f", v)[0]))
        elif w == 2:
            # 尝试当子消息
            sub = None
            try:
                sub = raw_parse(v)
            except Exception:
                pass
            if sub and len(sub) >= 1 and len(v) > 6:
                dump(v, depth + 1, maxdepth, "  f%d/w2[%d]" % (f, len(v)))
            else:
                print("%s  f%d/w2 = bytes[%d] %s" % (ind, f, len(v), v[:32].hex()))
        else:
            print("%s  f%d/w%d = %s" % (ind, f, w, v))


def main():
    ps = sys.argv[1:] or [".cap/rec/pvp1.bin"]
    for p in ps:
        if not os.path.exists(p):
            print("[skip] %s 不存在" % p)
            continue
        b = open(p, "rb").read()
        print("\n" + "=" * 70)
        print("[file] %s  %d bytes" % (os.path.basename(p), len(b)))
        print("  head: %s" % b[:40].hex())
        dump(b, 0, 3, "top")
    return 0


if __name__ == "__main__":
    sys.exit(main())
