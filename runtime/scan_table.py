"""扫 fighter table，把「小的 64 位整数」全部列出来 —— 找查克拉/替身次数/奥义点

fighter table 里的血量是 **64 位整数**（低 4 字节 = 值，高 4 字节 = 0），
所以 8 字节对齐处的 (低, 高) 组合才是完整值。这里同时打印 float32 视图。
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S

RANGE = 0x600


def int32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x))[0]


def scan(base, nbytes=RANGE):
    n = nbytes // 4
    addrs = [base + i * 4 for i in range(n)]
    vals = S.read_words(addrs)
    while len(vals) < n:
        vals.append(0)
    return vals


def interesting(vals, lo=0, hi=200):
    """8 字节对齐、低字在 [lo,hi]、高字为 0 → 疑似 64 位小整数"""
    out = []
    for i in range(0, len(vals) - 1, 2):
        lo32, hi32 = vals[i], vals[i + 1]
        v = int32(lo32)
        if hi32 != 0:
            continue
        if lo <= v <= hi:
            out.append((i * 4, v))
    return out


def dump_all(tag, base):
    vals = scan(base)
    print("=== %s base=0x%x ===" % (tag, base))
    for off, v in interesting(vals):
        print("  +0x%03X  int64=%d   f32=%g" % (off, v, f32(vals[off // 4])))
    return vals


def main():
    rec = S.load()
    if not rec:
        print("没有缓存，先 --locate")
        return
    self_base = rec["self_cur"] - 0x18
    opp_base = rec["opp_cur"] - 0x18
    vs = dump_all("SELF", self_base)
    vo = dump_all("OPP", opp_base)
    print("\n=== 两侧不同的小整数 ===")
    ms = dict(interesting(vs))
    mo = dict(interesting(vo))
    for off in sorted(set(ms) | set(mo)):
        a, b = ms.get(off), mo.get(off)
        if a != b:
            print("  +0x%03X  self=%s  opp=%s" % (off, a, b))


if __name__ == "__main__":
    main()
