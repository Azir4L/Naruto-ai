# -*- coding: utf-8 -*-
"""fs_find.py —— 按「多字段联合」在内存里找活的 C++ FighterState。

和之前所有的「按值搜」的区别：
    以前都只用**一个**值（满血 3105960）去找，于是命中一堆常量池副本。
    这里用**三个来自官方 proto 的字段联合**：
        hp       (字段 12) = 3105960   int64
        mp       (字段 13) = 4         int64
        skill1_cd(字段 20) = 12.0      float（满 CD 时的哨兵值）
    三者同时出现在同一个 ±0x400 窗口里，概率极低 —— 常量池不会这么排。

C++ 对象布局 = 字段声明顺序（protobuf 只定义顺序，不定义偏移），
所以 hp/mp/cd 的相对位置不固定，但「同一个结构体里都在」这件事是稳的。
命中后再做时序验证：打一发技能，看 skill1_cd 是否从 12.0 递减。
"""

import argparse
import struct

import nrtread as NR
import relaunch as R

HP_FULL = 3105960
ORBS_FULL = 4
CD_FULL = 12.0


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mb", type=float, default=8.0)
    ap.add_argument("--win", type=lambda s: int(s, 0), default=0x400)
    ap.add_argument("--max-hits", type=int, default=200)
    a = ap.parse_args()

    pid = int(R.pid())
    raw = su("cat /proc/%d/maps" % pid)
    segs = []
    for line in raw.splitlines():
        q = line.split()
        if len(q) != 5 or "rw" not in q[1]:
            continue
        try:
            lo, hi = [int(x, 16) for x in q[0].split("-")]
        except ValueError:
            continue
        if (hi - lo) >= a.min_mb * 1048576:
            segs.append((lo, hi))
    segs.sort(key=lambda t: -(t[1] - t[0]))
    print("[fs] pid=%d  段 %d 个 / %.0f MB"
          % (pid, len(segs), sum(h - l for l, h in segs) / 1048576.0))

    rd = NR.Reader()
    pat64 = struct.pack("<q", HP_FULL)
    pat32 = struct.pack("<i", HP_FULL)
    cd_b = struct.pack("<f", CD_FULL)

    hits = []
    # ★ 读大块必须走 `B`（block_bin，单次 ≤256 KB，68 MB/s）。
    #   `W`（block）在设备侧硬限 4096 字节，传 256 KB 会回 `ERR args`。
    CH = 256 * 1024
    for lo, hi in segs:
        cur = lo
        while cur < hi:
            n = min(CH, hi - cur)
            try:
                buf = bytes(rd.block_bin(cur, n))
            except Exception as e:
                if "unreadable" in str(e):
                    cur += n
                    continue
                raise
            for pat, kind in ((pat64, 64), (pat32, 32)):
                i = buf.find(pat)
                while i >= 0:
                    # 在 ±win 里找 mp==4 与 cd==12.0f
                    lo_i = max(0, i - a.win)
                    hi_i = min(len(buf), i + a.win)
                    sub = buf[lo_i:hi_i]
                    has_mp = (struct.pack("<q", ORBS_FULL) in sub
                              or struct.pack("<i", ORBS_FULL) in sub)
                    has_cd = cd_b in sub
                    if has_mp and has_cd:
                        hits.append((cur + i, kind, has_mp, has_cd))
                        if len(hits) >= a.max_hits:
                            break
                    i = buf.find(pat, i + 1)
            cur += n
    rd.close()

    print("[fs] 联合命中 %d 个" % len(hits))
    for addr, kind, mp, cd in hits[:40]:
        print("  0x%-14x int%d  mp=%s cd=%s" % (addr, kind, mp, cd))
    if not hits:
        print("  （无）")


if __name__ == "__main__":
    main()
