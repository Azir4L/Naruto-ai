"""mem_hp29 —— 在 sp3.bin 候选里按「最大值 == 3145785」硬筛

mem_hp28 的 1259 个「比例相符」全是概率噪声（3987 个随机 pair 里按 ±0.02 带宽
必然有上千个偶然落在同一比例）。真正的判据是**最大值必须等于自机满血常数**，
这个常数已由 mem_hp26 的 refine base 给出：3145785。
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S  # noqa: E402
import mem_hp26 as H  # noqa: E402
import mem_hp28 as M  # noqa: E402

FULL = 3145785


def main():
    p = os.path.join(M.CAP, "sp3.bin")
    addrs = M.parse_addrs(p)
    print("候选 %d 个" % len(addrs))

    maxs = M.read_chunk([a + 8 for a in addrs])
    hits = []
    for a, mw in zip(addrs, maxs):
        mx = mw - (1 << 32) if mw > (1 << 31) else mw
        if abs(mx - FULL) <= 2:
            hits.append((a, mx))
    print("最大值 == %d 的候选：%d 个" % (FULL, len(hits)))
    for a, mx in hits[:40]:
        print("   0x%x  max=%d" % (a, mx))

    if not hits:
        print("（若为 0，说明自机那一组不是 stride=8 的相邻布局，或最大值不是 3145785）")
        return

    cur = M.read_chunk([a for a, _ in hits])
    bar = H.bar_self()
    print("\n血条 self=%.4f" % bar)
    for (a, mx), cw in zip(hits, cur):
        c = cw - (1 << 32) if cw > (1 << 31) else cw
        print("   0x%x  cur=%d  max=%d  ratio=%.4f  diff=%+.4f"
              % (a, c, mx, c / mx, c / mx - bar))


if __name__ == "__main__":
    main()
