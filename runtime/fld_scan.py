#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fld_scan.py —— 从已知坐标出发，按官方 FighterState 字段恒等式撬开邻居字段

为什么这么做
------------
`models/nn/state_schema.json` 里 `FighterState` 的 51 个字段是**官方明文**的
（从 `libLocalAIService.so` 的 `.rodata` 里剥出来的 FileDescriptorProto）：

    #3  distance_x          #4  distance_z
    #6  distance_from_left  #7  distance_from_right
    #8  distance_from_top   #9  distance_from_bottom

这四个距离是**坐标的确定性函数**：

    distance_from_left  = x + HALF_X
    distance_from_right = HALF_X - x          （两者之和恒等于场地宽 15.5）
    distance_from_top   = h + HALF_H
    distance_from_bottom= HALF_H - h          （h = (y - z) / sqrt(2)）

我们已经有**我方坐标地址**（`models/pos_field.json` 的 `self_cur`）。
所以不必再找「整块 protobuf 活对象」（六条判据全灭），改为：
**在坐标地址附近扫浮点，找同时满足「左右成对和为 15.5」且「L ≈ x + 7.75」的一对**
→ 命中即证明「这几个字段和坐标在同一个对象里」，然后继续向两侧扩张找别的字段。

这条路不需要官方 AI 实例化（训练场就能做），也不需要解码 protobuf。

判据（三道，必须全过）
----------------------
A. L + R ≈ WIDTH（默认 15.5），误差 < 0.02
B. L ≈ x + WIDTH/2，误差 < 0.15
C. 两个偏移的间距 |o2 - o1| 在合理范围（默认 4 ~ 0x800），且两值都不是哨兵

用法
----
    py runtime/fld_scan.py --self                 # 用 pos_field.json 的我方地址
    py runtime/fld_scan.py --opp                  # 用敌方地址
    py runtime/fld_scan.py --addr 0x7c0d0017b3b0 --span 0x20000
    py runtime/fld_scan.py --self --dump 0x40     # 额外 dump 命中点周围
"""
import argparse
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread as NR              # noqa: E402
import pos_live as PL             # noqa: E402

ROOT = os.path.dirname(HERE)
POSF = os.path.join(ROOT, "models", "pos_field.json")

WIDTH = 15.5          # 场地宽（distance_from_left + right 的实测恒等式）
HALF_X = WIDTH / 2.0
SENT = -12345.0       # nrtread 对未映射地址的哨兵


def open_reader():
    NR.reset_reader()
    return NR.Reader()


def f32(buf, off):
    return struct.unpack_from("<f", buf, off)[0]


def scan(buf, base, x, span, width, tol_pair, tol_x, gap_lo, gap_hi, top):
    """在 buf 里找满足左右距离恒等式的 (L, R) 对。"""
    n = len(buf) - 4
    # 先收集「像距离」的所有 offset：有限、[0, width*1.5]、非哨兵
    cand = []
    for o in range(0, n, 4):
        v = f32(buf, o)
        if not math.isfinite(v) or v == SENT:
            continue
        if v < -1.0 or v > width * 1.5:
            continue
        cand.append((o, v))
    if not cand:
        return []

    # 用 dict 加速：值 → offset 列表（值按 0.005 量化）
    buckets = {}
    for o, v in cand:
        k = int(round(v / 0.005))
        buckets.setdefault(k, []).append((o, v))

    out = []
    for o1, L in cand:
        # B 门：L ≈ x + half
        if abs(L - (x + HALF_X)) > tol_x:
            continue
        want = width - L
        kc = int(round(want / 0.005))
        for dk in (-1, 0, 1):
            for o2, R in buckets.get(kc + dk, ()):
                if o2 == o1:
                    continue
                if abs(L + R - width) > tol_pair or abs(R - (HALF_X - x)) > tol_x:
                    continue
                gap = abs(o2 - o1)
                if gap < gap_lo or gap > gap_hi:
                    continue
                out.append((base + o1, L, base + o2, R, gap, o2 - o1))
    # 去重（同一对被两个方向各记一次）
    seen, uniq = set(), []
    for a, L, b, R, gap, d in sorted(out, key=lambda t: (min(t[0], t[2]), abs(t[5]))):
        k = (min(a, b), max(a, b))
        if k in seen:
            continue
        seen.add(k)
        uniq.append((a, L, b, R, gap, d))
    return uniq[:top]


def live_pos(rd, addr):
    """读位置三元组：记录 +0x00 / +0x04 / +0x08。"""
    b = rd.block_bin(addr, 12)
    return struct.unpack("<3f", b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", action="store_true", dest="use_self")
    ap.add_argument("--opp", action="store_true", dest="use_opp")
    ap.add_argument("--addr", default="")
    ap.add_argument("--span", default="0x20000", help="前后各扫多少字节")
    ap.add_argument("--width", type=float, default=WIDTH)
    ap.add_argument("--tol-pair", type=float, default=0.02)
    ap.add_argument("--tol-x", type=float, default=0.15)
    ap.add_argument("--gap-lo", type=float, default=4)
    ap.add_argument("--gap-hi", type=float, default=0x800)
    ap.add_argument("--top", type=int, default=24)
    ap.add_argument("--dump", default="", help="命中点周围 dump 多大（hex）")
    a = ap.parse_args()

    d = json.load(open(POSF, encoding="utf-8"))
    pid = d.get("pid")

    if a.addr:
        addr = int(a.addr, 16)
    elif a.use_opp:
        addr = int(d.get("opp_cur") or "0", 16)
    else:
        addr = int(d.get("self_cur") or d.get("self_t") or "0", 16)
    if not addr:
        raise SystemExit("没有可用地址（pos_field.json 里 %s 为空）" % ("opp_cur" if a.use_opp else "self_cur"))

    rd = open_reader()
    p = rd.pid()
    print("[fld] reader pid=%s  pos_field pid=%s" % (p, pid))
    if pid and str(p) != str(pid):
        print("[fld] ⚠ pid 不一致，坐标地址可能已失效")

    x, y, z = live_pos(rd, addr)
    h = (y - z) / math.sqrt(2.0)
    print("[fld] addr=0x%x  pos=(%.4f, %.4f, %.4f)  h=%.4f" % (addr, x, y, z, h))
    print("[fld] 目标：distance_from_left≈%.4f  distance_from_right≈%.4f  （和 %.4f）"
          % (x + HALF_X, HALF_X - x, a.width))
    print("[fld] 目标：distance_from_top≈%.4f  distance_from_bottom≈%.4f  （h=%.4f）"
          % (h + 2.0, 2.0 - h, h))

    span = int(a.span, 16)
    lo = addr - span
    if lo < 0:
        lo = 0
    total = span * 2

    print("[fld] 读 0x%x .. 0x%x（%d 字节，分块）" % (lo, lo + total, total))
    chunks, step, cur = [], 256 * 1024, lo
    while cur < lo + total:
        ln = min(step, lo + total - cur)
        try:
            chunks.append(rd.block_bin(cur, ln))
        except Exception as e:
            chunks.append(b"\x00" * ln)
            print("[fld]   跳过 0x%x+%d：%s" % (cur, ln, e))
        cur += ln
    buf = b"".join(chunks)
    print("[fld] 实读 %d 字节" % len(buf))

    print("\n[fld] === 左右距离对（L+R≈%.2f，L≈x+%.2f）===" % (a.width, HALF_X))
    hits = scan(buf, lo, x, span, a.width, a.tol_pair, a.tol_x,
                a.gap_lo, a.gap_hi, a.top)
    if not hits:
        print("  （0 个）")
    for addr1, L, addr2, R, gap, sgn in hits:
        print("  L@0x%-14x = %-10.5f   R@0x%-14x = %-10.5f   间距 %d（%+d）"
              % (addr1, L, addr2, R, gap, sgn))

    # ------------------------------------------------------ 上下距离对
    print("\n[fld] === 上下距离对（T+B≈4.0，T≈h+2.0）===")
    # 复用 scan 的 logic 但换参考量
    cand = []
    for o in range(0, len(buf) - 4, 4):
        v = f32(buf, o)
        if not math.isfinite(v) or v == SENT:
            continue
        if v < -1.0 or v > 6.0:
            continue
        cand.append((o, v))
    buckets = {}
    for o, v in cand:
        buckets.setdefault(int(round(v / 0.005)), []).append((o, v))
    vhits = []
    H = 4.0
    for o1, T in cand:
        if abs(T - (h + H / 2.0)) > a.tol_x:
            continue
        want = H - T
        kc = int(round(want / 0.005))
        for dk in (-1, 0, 1):
            for o2, B in buckets.get(kc + dk, ()):
                if o2 == o1:
                    continue
                if abs(T + B - H) > a.tol_pair:
                    continue
                g = abs(o2 - o1)
                if g < a.gap_lo or g > a.gap_hi:
                    continue
                vhits.append((lo + o1, T, lo + o2, B, g, o2 - o1))
    if not vhits:
        print("  （0 个）")
    for addr1, T, addr2, B, gap, sgn in vhits[:8]:
        print("  T@0x%-14x = %-10.5f   B@0x%-14x = %-10.5f   间距 %d（%+d）"
              % (addr1, T, addr2, B, gap, sgn))

    # ------------------------------------------------------ dump 邻域
    if a.dump:
        s = int(a.dump, 16)
        anchors = [h[0] for h in hits[:4]] + [h[2] for h in hits[:4]]
        if anchors:
            print("\n[fld] === 命中邻域 dump（±0x%x）===" % s)
            for an in sorted(set(anchors))[:6]:
                print("  --- 围绕 0x%x ---" % an)
                for off in range(-s, s + 1, 4):
                    aa = an + off
                    if aa < lo or aa + 4 > lo + len(buf):
                        continue
                    v = f32(buf, aa - lo)
                    mark = " ★" if aa in anchors else ""
                    if abs(v) < 1e-9:
                        continue
                    print("    %+6d (0x%x) = %-14.6f%s" % (off, aa, v, mark))

    print("\n[fld] 下一步：命中的地址就是 distance_from_left/right 的真身；"
          "用 --dump 看它周围还有什么，然后拿字段恒等式继续扩张。")


if __name__ == "__main__":
    main()
