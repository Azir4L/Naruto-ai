#!/usr/bin/env python
"""nn_tensor.py —— 从 TfLiteTensor 描述符反查 data 缓冲

## 思路

`nn_hook.py --scan-dims --dims 1,1008` 已证明能扫到 dims 数组（int32 pattern
`01000000 F0030000`）。一张 `TfLiteTensor` 在内存里的样子（tflite 2.x x86_64）：

    +0x00  TfLiteType type      (int32)
    +0x04  <padding>
    +0x08  TfLiteIntArray* dims (指针，指向 [rank, d0, d1, ...])
    +0x10  void* data           ★ 每帧被写入的那块
    +0x18  ...
    +0x30  char* name           (指针，指向张量名)

所以正确做法不是「找 dims pattern 当 tensor 起点」，而是：
找 dims 数组本身（它的首元素是 rank=1、次元素 1008），
然后**在它附近的 qword 里找指向 data 的指针** —— 拿到后直接验「值域 + 时域平滑」。

## 判据（三道，缺一不可）

1. 指针可读，长度 1008×4 = 4032 字节全部映射；
2. 值域：`max|v| < 8` 且 `std > 0.005` 且无 NaN/Inf；
3. 时域：连拍 6 次（间隔 0.4 s），逐元素 `lag-1 自相关 > 0.6` 的元素 ≥ 60%。

第 3 条是 2026-11-05 两次证伪换来的：白噪声能通过前两条。

## 用法

    py nn_tensor.py --find              # 扫段找 dims 数组 → 反查 data
    py nn_tensor.py --at 0xADDR         # 直接验一个候选 data 指针
"""
import argparse
import json
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread  # noqa: E402

MAXB = 256 * 1024
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(HERE, "..", "models", "nn_tensor.json")

# 实战里模型 arena 出现过的段（每次战斗地址会变，所以 --find 会重扫）
SEGS = [
    (0x7362c43b1000, 0x7362cb58c000),
    (0x7362b0d0c000, 0x7362b9d0c000),
    (0x7362f0000000, 0x736310000000),
]

PAT = struct.pack("<ii", 1, 1008)      # dims = {1, 1008}
PAT2 = struct.pack("<ii", 1008, 1)


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            b = None
        if b and len(b) == ln:
            mv[cur:cur + ln] = b
        cur += ln
    return bytes(buf)


def find_pat(rd, lo, buf, pat):
    hits = []
    i = buf.find(pat)
    while i >= 0:
        hits.append(lo + i)
        i = buf.find(pat, i + 1)
    return hits


def qwords_near(buf, lo, addr, span=0x120):
    """在 addr 附近取所有像指针的 qword（返回 (存放地址, 值)）。"""
    base = addr - lo
    a = max(0, base - span) & ~7
    b = min(len(buf), base + span)
    out = []
    for off in range(a, b, 8):
        if off + 8 > len(buf):
            break
        v = struct.unpack_from("<Q", buf, off)[0]
        if 0x1000000000 < v < 0x800000000000:
            out.append((lo + off, v))
    return out


def probe_data(rd, addr, dim=1008):
    """读一次 data 指针，做静态值域判断。"""
    try:
        b = rd.block_bin(addr, dim * 4)
    except Exception as e:
        return None, "读失败 %s" % e
    if not b or len(b) != dim * 4:
        return None, "读不全"
    v = np.frombuffer(b, dtype="<f4").astype(np.float64)
    if not np.isfinite(v).all():
        return None, "含 NaN/Inf"
    m = float(np.abs(v).max())
    if m > 8.0:
        return None, "max|v| %.3g 超限" % m
    sd = float(v.std())
    if sd < 0.005:
        return None, "std %.5f 太小" % sd
    return v, "max|v| %.2f std %.4f mean %.4f" % (m, sd, float(v.mean()))


def temporal(rd, addr, dim=1008, shots=6, gap=0.40):
    """连拍若干次，算逐元素 lag-1 自相关占比。"""
    rows = []
    for k in range(shots):
        try:
            b = rd.block_bin(addr, dim * 4)
        except Exception:
            return None, "连拍失败"
        if not b or len(b) != dim * 4:
            return None, "连拍读不全"
        rows.append(np.frombuffer(b, dtype="<f4").astype(np.float64))
        if k + 1 < shots:
            time.sleep(gap)
    S = np.stack(rows)
    if not np.isfinite(S).all():
        return None, "含 NaN/Inf"
    X = S[:-1] - S[:-1].mean(axis=0)
    Y = S[1:] - S[1:].mean(axis=0)
    num = (X * Y).sum(axis=0)
    den = np.sqrt((X * X).sum(axis=0) * (Y * Y).sum(axis=0))
    ac = num / (den + 1e-12)
    sd = S.std(axis=0)
    good = (ac > 0.60) & (sd > 0.005)
    frac = float(good.mean())
    return dict(S=S, ac=ac, sd=sd, frac=frac,
                ac_p50=float(np.median(ac)), ac_p90=float(np.percentile(ac, 90)),
                sd_p50=float(np.median(sd))), \
        "自相关>0.6 且 std>0.005 的元素占比 %.1f%%（p50 ac %.2f）" % (frac * 100, np.median(ac))


def cmd_at(a):
    rd = nrtread.open_reader()
    ad = int(a.at, 16)
    v, why = probe_data(rd, ad)
    print("[tensor] %#x 静态: %s" % (ad, why))
    if v is None:
        return 2
    r, why2 = temporal(rd, ad, shots=a.shots, gap=a.gap)
    print("[tensor] 时域: %s" % why2)
    if r is None:
        return 3
    if r["frac"] < a.min_frac:
        print("[tensor] 判否：真状态应 ≥ %.0f%%" % (a.min_frac * 100))
        return 4
    print("[tensor] ★ 通过！")
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_tensor_%d.npz" % int(time.time()))
    np.savez_compressed(out, S=r["S"], addr=ad, pid=int(a_pid()))
    print("[tensor] 落盘", out)
    return 0


def a_pid():
    try:
        import relaunch as R
        return R.pid()
    except Exception:
        return -1


def cmd_find(a):
    rd = nrtread.open_reader()
    print("[tensor] pid=%s 扫 %d 段" % (a_pid(), len(SEGS)))
    cands = []
    for si, (lo, hi) in enumerate(SEGS):
        t0 = time.time()
        try:
            buf = readseg(rd, lo, hi)
        except Exception as e:
            print("[tensor] 段%d 读失败 %s" % (si, e))
            continue
        hits = find_pat(rd, lo, buf, PAT) + find_pat(rd, lo, buf, PAT2)
        print("[tensor] 段%d %#x  %dMB  dims 命中 %d  (%.1fs)"
              % (si, lo, (hi - lo) >> 20, len(hits), time.time() - t0))
        for h in hits[:40]:
            for holder, val in qwords_near(buf, lo, h):
                if val == 0:
                    continue
                cands.append((h, holder, val))
    print("[tensor] 候选 data 指针 %d 个（去重后 %d）"
          % (len(cands), len({c[2] for c in cands})))
    seen = set()
    best = None
    for h, holder, val in cands:
        if val in seen:
            continue
        seen.add(val)
        v, why = probe_data(rd, val)
        tag = "静态OK" if v is not None else why
        if v is None:
            continue
        print("[tensor] 静态候选 data=%#x (dims@%#x holder=%#x)  %s"
              % (val, h, holder, why))
        r, why2 = temporal(rd, val, shots=a.shots, gap=a.gap)
        if r is None:
            print("          时域 %s" % why2)
            continue
        print("          时域 %s" % why2)
        if r["frac"] >= a.min_frac:
            print("          ★★★ 通过 %.0f%%" % (r["frac"] * 100))
            if best is None or r["frac"] > best[1]["frac"]:
                best = (val, r)
    if best is None:
        print("[tensor] 未找到（共验 %d 个）" % len(seen))
        return 2
    ad, r = best
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_tensor_%d.npz" % int(time.time()))
    np.savez_compressed(out, S=r["S"], addr=ad, pid=a_pid())
    print("[tensor] 落盘 %s" % out)
    json.dump(dict(addr="0x%x" % ad, frac=r["frac"], npz=out),
              open(OUT, "w", encoding="utf-8"), indent=1)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--at", default="")
    ap.add_argument("--shots", type=int, default=6)
    ap.add_argument("--gap", type=float, default=0.40)
    ap.add_argument("--min-frac", type=float, default=0.60,
                    dest="min_frac")
    a = ap.parse_args()
    if a.at:
        return cmd_at(a)
    return cmd_find(a)


if __name__ == "__main__":
    sys.exit(main())
