"""按 stride 扫内存找「逐帧结构体数组」——比连续小整数数组更贴近真实布局。

依据 f1 的实测结构（列统计）：
    col2 = 8 种 00..08      ← 按钮码（最多 8 种）
    col10 = 5 种 01..05     ← 阶段
    col11 = 2 种 01|02      ← 我方/敌方

也就是说**解码后的数组很可能是结构体数组**（每个元素含按钮 + 参数），
不是裸的连续小整数。所以正确扫法是：固定 stride，取第 k 个字节，
看这条「采样序列」是否长度对得上帧数、取值集中在小整数。

判据（缺一不可）：
  1. 采样序列长度 ≈ 帧数（±30%）
  2. 取值 ≤ vmax 且唯一值 ≥ 2（不能全 0）
  3. 主导值占比 ≤ 0.99（有变化），且 ≥ 0.05（不是纯随机）

用法：
  py -u replay_stride.py --scan --frames 1630
  py -u replay_stride.py --scan --frames 1630 --mb 8 --stride-max 24
"""
import argparse
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread as NR                       # noqa: E402
import proto_find as PD                    # noqa: E402

CHUNK = 256 * 1024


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


def score_series(vals, vmax):
    """返回 (ok, uniq, dom, head) 或 None。"""
    n = len(vals)
    if n < 16:
        return None
    c = Counter(vals)
    if max(c) > vmax:
        return None
    uniq = len(c)
    if uniq < 2:
        return None
    dom = c.most_common(1)[0][1] / float(n)
    if dom > 0.999 or dom < 0.02:
        return None
    return uniq, dom, list(vals[:20])


def scan_buf(buf, base, nframes, smin, smax, tol, vmax, top):
    hits = []
    n = len(buf)
    lo_n = int(nframes * (1 - tol))
    hi_n = int(nframes * (1 + tol))
    for st in range(smin, smax + 1):
        # 需要的字节数
        need = hi_n * st
        if need > n:
            continue
        max_off = min(st, n - lo_n * st)
        for off in range(max_off):
            vals = buf[off::st]
            L = len(vals)
            if L < lo_n:
                continue
            if L > hi_n:
                vals = vals[:hi_n]
                L = hi_n
            r = score_series(vals, vmax)
            if not r:
                continue
            uniq, dom, head = r
            hits.append({"addr": base + off, "stride": st, "off": off,
                         "len": L, "uniq": uniq, "dom": round(dom, 4),
                         "head": head})
            if len(hits) > top * 40:
                return hits
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--frames", type=int, default=1630)
    ap.add_argument("--mb", type=float, default=8.0)
    ap.add_argument("--stride-min", type=int, default=2)
    ap.add_argument("--stride-max", type=int, default=24)
    ap.add_argument("--tol", type=float, default=0.30)
    ap.add_argument("--vmax", type=int, default=16)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--seg", default="", help="只扫这一段（0xLO-0xHI）")
    a = ap.parse_args()

    NR.reset_reader()
    rd = NR.Reader()
    if a.seg:
        lo, hi = [int(x, 16) for x in a.seg.split("-")]
        segs = [(lo, hi)]
    else:
        segs = sorted(PD.segs(min_mb=a.mb), key=lambda x: -(x[1] - x[0]))
    print("[stride] pid=%s 段 %d 个 / %.0f MB  目标帧数 %d  stride %d..%d"
          % (rd.pid(), len(segs), sum((b - a2) for a2, b in segs) / 1048576.0,
             a.frames, a.stride_min, a.stride_max))

    allhits = []
    for lo, hi in segs:
        buf = read_seg(rd, lo, hi)
        if not buf:
            continue
        hs = scan_buf(buf, lo, a.frames, a.stride_min, a.stride_max,
                      a.tol, a.vmax, a.top)
        if hs:
            print("  段 0x%x (%.1f MB) → %d 个" % (lo, (hi - lo) / 1048576.0, len(hs)))
            allhits += hs
        if len(allhits) >= a.top * 20:
            break

    # 打分：唯一值多 + 长度贴近 + stride 小 优先
    def key(h):
        return (-h["uniq"], abs(h["len"] - a.frames), h["stride"])

    allhits.sort(key=key)
    print("\n[stride] 候选 %d 个（按唯一值降序）:" % len(allhits))
    for h in allhits[:a.top]:
        print("  0x%-14x stride=%-3d off=%-2d len=%-5d uniq=%-3d dom=%.3f  %s"
              % (h["addr"], h["stride"], h["off"], h["len"], h["uniq"], h["dom"],
                 " ".join("%d" % v for v in h["head"][:16])))


if __name__ == "__main__":
    main()
