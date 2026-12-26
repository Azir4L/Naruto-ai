"""在 fighter table 更大范围内找「小整数」字段（奥义点 0..4 / 替身次数 / 秘卷次数）

    py find_small.py            默认扫 self/opp 各 0x2000 字节
    py find_small.py 0x4000      指定范围
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S

MAXV = 8


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def snap(base, rng):
    n = rng // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def small_ints(vals):
    """8 字节对齐、高 4 字节为 0、低 4 字节在 [0, MAXV]"""
    out = []
    for i in range(0, len(vals) - 1, 2):
        if vals[i + 1] != 0:
            continue
        x = i32(vals[i])
        if 0 <= x <= MAXV:
            out.append((i * 4, x))
    return out


def main():
    rng = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x2000
    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    ob = rec["opp_cur"] - 0x18
    print("扫描范围 0x%X，self 0x%x / opp 0x%x" % (rng, sb, ob))

    t0 = time.time()
    a_s, a_o = snap(sb, rng), snap(ob, rng)
    print("第一遍 %.1fs" % (time.time() - t0))
    time.sleep(2.0)
    t0 = time.time()
    b_s, b_o = snap(sb, rng), snap(ob, rng)
    print("第二遍 %.1fs（间隔 2 秒）" % (time.time() - t0))

    ss = dict(small_ints(a_s))
    so = dict(small_ints(a_o))
    ss2 = dict(small_ints(b_s))
    so2 = dict(small_ints(b_o))
    print("\nSELF 小整数（0..%d）：" % MAXV)
    for off in sorted(set(ss) | set(ss2)):
        v1, v2 = ss.get(off, "-"), ss2.get(off, "-")
        mark = "  ★变化" if v1 != v2 else ""
        print("  +0x%04X  %s → %s%s" % (off, v1, v2, mark))
    print("\nOPP 小整数（0..%d）：" % MAXV)
    for off in sorted(set(so) | set(so2)):
        v1, v2 = so.get(off, "-"), so2.get(off, "-")
        mark = "  ★变化" if v1 != v2 else ""
        print("  +0x%04X  %s → %s%s" % (off, v1, v2, mark))


if __name__ == "__main__":
    main()
