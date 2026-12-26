# -*- coding: utf-8 -*-
"""cfg_probe.py —— 快速判定 .cap/nt/game_settings_* 这类配置文件的编码方式。

依次尝试：zlib / gzip / bz2 / lzma / lz4(裸块) / 单字节 XOR 找 '{' / 全 0xFF 取反 / 前 256 字节熵。
只输出判定结果，不做完整解密。

用法：py -u prog/cfg_probe.py
"""
import os
import sys
import zlib
import gzip
import bz2
import lzma
import math
from collections import Counter


def entropy(b):
    c = Counter(b)
    n = len(b)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def try_decompress(b, name):
    for label, fn in (("zlib", lambda x: zlib.decompress(x)),
                      ("zlib-raw", lambda x: zlib.decompress(x, -15)),
                      ("gzip", lambda x: gzip.decompress(x)),
                      ("bz2", lambda x: bz2.decompress(x)),
                      ("lzma", lambda x: lzma.decompress(x))):
        try:
            out = fn(b)
            if len(out) > 100:
                print("  [%s] %s OK -> %d B  head=%r" % (name, label, len(out), out[:80]))
                return True
        except Exception:
            pass
    return False


def try_lz4(b, name):
    """裸 LZ4 block：token(高4位字面量长度, 低4位匹配长度)，这里只试最常见的「全字面量」开头。"""
    try:
        import lz4.block as lb
        for mode in ("high_compression", "default"):
            try:
                out = lb.decompress(b, store_size=False) if mode == "default" else \
                      lb.decompress(b, uncompressed_size=len(b) * 20)
                if out and len(out) > 100:
                    print("  [%s] lz4/%s OK -> %d B head=%r" % (name, mode, len(out), out[:60]))
                    return True
            except Exception:
                pass
    except ImportError:
        return False
    return False


def try_xor(b, name):
    """单字节 XOR：找一个 key 让结果里 '{' 出现次数最多，且前 200 字节里 '{' 在开头 8 字节内。"""
    best = None
    for k in range(1, 256):
        x = bytes(c ^ k for c in b[:4096])
        n = x.count(0x7B)          # '{'
        if n == 0:
            continue
        pos = x.find(b"{")
        score = (n, -pos)
        if best is None or score > best[0]:
            best = (score, k, x)
    if best:
        (score, k, x) = best
        print("  [%s] XOR key=0x%02X  '{' x%d  first@%d  head=%r" %
              (name, k, score[0], -score[1], x[:80]))
        return True
    return False


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    d = os.path.join(os.path.dirname(here), ".cap", "nt")
    names = sys.argv[1:] or ["game_settings_pvp_67", "game_settings_allninja_70",
                             "ext_conf", "game_settings_2025_v3"]
    for nm in names:
        p = os.path.join(d, nm)
        if not os.path.exists(p):
            print("[skip] %s 不存在" % nm)
            continue
        b = open(p, "rb").read()
        print("\n=== %s  %d B  entropy=%.3f  head=%s" %
              (nm, len(b), entropy(b[:65536]), b[:16].hex(" ")))
        got = try_decompress(b, nm)
        got = try_lz4(b, nm) or got
        if not got:
            try_xor(b, nm)


if __name__ == "__main__":
    main()
