"""回放播放期间判定「场上是否真的有 Fighter 对象」——用已知结构指纹。

依据（训练场实测、多次复现）：
    HealthBar 组件结构体在基址 +0x0F8 处恒为 124238，+0x100 恒为 256，+0x198 恒为 1。
    这三个值组合的偶然命中率极低，是可靠的「这里有 HealthBar」信号。

如果回放里能扫到它们，说明回放不是纯视频，而是**真的实例化了战斗对象**，
那么就能用现有 htable/pos 那套方法在回放里读状态 —— 也就拿到了
「人类操作 → 状态变化」的配对数据，不需要解 f1 编码。

用法：
  py -u replay_probe.py --scan
  py -u replay_probe.py --scan --mb 4 --verify 40
"""
import argparse
import os
import struct
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread as NR                       # noqa: E402
import proto_find as PD                    # noqa: E402

CHUNK = 256 * 1024
F1 = 124238          # +0x0F8
F2 = 256             # +0x100
F3v = 1              # +0x198


def read_seg(rd, lo, hi):
    buf = bytearray()
    a = lo
    while a < hi:
        n = min(CHUNK, hi - a)
        try:
            buf += rd.block_bin(a, n)
        except Exception:
            break
        a += n
    return bytes(buf)


def find_fp(buf, base):
    """在 buf 里找 +0x0F8=124238 且 +0x100=256 且 +0x198=1 的位置（返回结构体基址）。"""
    needle = struct.pack("<i", F1)
    out = []
    pos = 0
    while True:
        i = buf.find(needle, pos)
        if i < 0:
            break
        pos = i + 1
        # i 是 +0x0F8 的位置 → 基址 = i - 0xF8
        cand = i - 0xF8
        if cand < 0:
            continue
        o = cand + 0x100
        p = cand + 0x198
        if o + 4 > len(buf) or p + 4 > len(buf):
            continue
        v2 = struct.unpack_from("<i", buf, o)[0]
        v3 = struct.unpack_from("<i", buf, p)[0]
        if v2 == F2 and v3 == F3v:
            out.append(base + cand)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--mb", type=float, default=4.0)
    ap.add_argument("--verify", type=int, default=0, help="对前 N 个候选读 hp（+0x18/+0x20）")
    a = ap.parse_args()

    NR.reset_reader()
    rd = NR.Reader()
    segs = sorted(PD.segs(min_mb=a.mb), key=lambda x: -(x[1] - x[0]))
    print("[probe] pid=%s 段 %d 个 / %.0f MB（找 HealthBar 指纹）"
          % (rd.pid(), len(segs), sum((b - a2) for a2, b in segs) / 1048576.0))

    hits = []
    for lo, hi in segs:
        buf = read_seg(rd, lo, hi)
        if not buf:
            continue
        hs = find_fp(buf, lo)
        if hs:
            print("  段 0x%x (%.1f MB) → %d 个" % (lo, (hi - lo) / 1048576.0, len(hs)))
            hits += hs
    print("\n[probe] 共 %d 个 HealthBar 候选" % len(hits))
    for ad in hits[:20]:
        print("   0x%x" % ad)

    if a.verify and hits:
        n = min(a.verify, len(hits))
        addrs = []
        for ad in hits[:n]:
            addrs += [ad + 0x18, ad + 0x20]
        vals = rd.read_i32(addrs)
        print("\n[probe] 前 %d 个候选的 hp cur/max:" % n)
        for k in range(n):
            cur, mx = vals[k * 2], vals[k * 2 + 1]
            ratio = (cur / mx) if mx else 0.0
            print("   0x%-14x %10d / %-10d = %.4f%s"
                  % (hits[k], cur, mx, ratio,
                     "  ★看起来像活的血量" if 0 < ratio <= 1.2 and mx > 10000 else ""))


if __name__ == "__main__":
    main()
