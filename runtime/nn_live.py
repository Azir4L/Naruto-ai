#!/usr/bin/env python
"""nn_live.py —— 在**实战进行中**抓内置 AI 的 `state_normalized[1008]` 输入缓冲

## 为什么需要它

`nn_hook.py --find` 能在训练场/大厅里找到 **tflite 模型本体**（张量名字符串），
但那时 AI 没实例化；而 `state_normalized` 的**数据缓冲**只在真实战斗里被刷新，
且**每局重建**（战斗一结束就归零到 0.0）。

所以必须在「战斗中」这一小段窗口内完成：
  1. 一次整段读 → 用**值域 + std + 全 finite** 初筛 1008 窗口；
  2. 立刻再读一次 → 只有**真的每帧刷新**的窗口才留；
  3. 落盘候选 + 结构（6×168 段均值），供后续扰动实验反推语义。

## 用法

    py nn_live.py --scan              # 战斗中扫一遍（约 40 s）
    py nn_live.py --watch 0xADDR      # 盯住某地址，打印每拍变化
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread      # noqa: E402
import nn_hook as H  # noqa: E402

DIM = 1008
BLOCK = DIM * 4
OUT = os.path.join(HERE, "..", "models", "nn_live.json")


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(H.MAXB, n - cur)
        b = rd.block_bin(lo + cur, ln)
        if not b or len(b) != ln:
            raise RuntimeError("read fail at %#x" % (lo + cur))
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4").copy()


def windows_stat(a):
    """1008 元窗口的 mean / std / finite 比例（向量化）。"""
    n = a.size
    if n < DIM:
        return None
    x = np.where(np.isfinite(a), a, np.nan)
    fin = np.isfinite(a).astype(np.float32)
    ones = np.ones(DIM, np.float32)
    cnt = np.convolve(fin, ones, "valid")
    s = np.convolve(np.nan_to_num(x, nan=0.0), ones, "valid")
    s2 = np.convolve(np.nan_to_num(x * x, nan=0.0), ones, "valid")
    m = s / DIM
    var = np.maximum(s2 / DIM - m * m, 0.0)
    return cnt, m, np.sqrt(var)


def cmd_scan(a):
    rd = nrtread.open_reader()
    pid, rows = H.segs(min_mb=a.min_mb, max_mb=a.max_mb)
    tot = sum(r[2] for r in rows)
    print("[live] pid=%s  段 %d / %.0f MB" % (pid, len(rows), tot))
    cands = []
    t0 = time.time()
    for lo, hi, mb, nm in rows:
        if mb < a.min_mb:
            continue
        try:
            A = readseg(rd, lo, hi)
        except Exception as e:
            print("  段 %#x 读失败 %s" % (lo, e))
            continue
        w = windows_stat(A)
        if w is None:
            continue
        cnt, m, sd = w
        ok = ((cnt > DIM - 1) & (np.abs(m) < 1.0)
              & (sd > 0.02) & (sd < 0.60))
        idx = np.nonzero(ok)[0]
        print("  段 %#x %6.1fMB  合格窗 %d" % (lo, mb, idx.size))
        step = max(1, 4096 // 4 // DIM)
        keep = []
        for i in idx:
            if keep and i - keep[-1] < step:
                if sd[i] > sd[keep[-1]]:
                    keep[-1] = i
            else:
                keep.append(int(i))
        for i in keep[:a.per_seg]:
            cands.append((lo, i, mb))
    print("[live] 初筛 %d 个窗口 / %.0fs" % (len(cands), time.time() - t0))

    # 第二次读：只有真的刷新的才是输入缓冲
    # ★ 只读每个候选窗口自己的 4032 字节（两次、间隔 0.10 s），不要重读整段 ——
    #   之前重读整段要 20~30 s，两次采样之间状态早跑完了，全部判死。
    live = []
    for lo, i, mb in cands:
        ad = lo + i * 4
        try:
            a = rd.block_bin(ad, BLOCK)
        except Exception:
            continue
        if not a or len(a) != BLOCK:
            continue
        time.sleep(0.10)
        try:
            b = rd.block_bin(ad, BLOCK)
        except Exception:
            continue
        if not b or len(b) != BLOCK:
            continue
        d = np.frombuffer(a, dtype="<f4")
        e = np.frombuffer(b, dtype="<f4")
        chg = int((~((d == e) | (np.isnan(d) & np.isnan(e)))).sum())
        if chg >= a.min_chg:
            v = e
            segs = [round(float(np.nanmean(v[k * 168:(k + 1) * 168])), 4)
                    for k in range(6)]
            live.append(dict(addr="0x%x" % ad, chg=chg,
                             mean=round(float(np.nanmean(v)), 5),
                             std=round(float(np.nanstd(v)), 5),
                             rng=[round(float(np.nanmin(v)), 3),
                                  round(float(np.nanmax(v)), 3)],
                             seg6=segs))
    live.sort(key=lambda d: -d["chg"])
    print("\n[live] 每帧刷新的候选 %d 个：" % len(live))
    for d in live[:a.top]:
        print("  %s  chg %4d  std %.4f  rng %s  seg6 %s"
              % (d["addr"], d["chg"], d["std"], d["rng"], d["seg6"]))
    json.dump(dict(pid=int(pid), t=time.time(), hits=live),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[live] 写入 %s" % OUT)
    return 0


def cmd_watch(a):
    rd = nrtread.open_reader()
    ad = int(a.watch, 16)
    prev = None
    t0 = time.time()
    for k in range(a.n):
        b = rd.block_bin(ad, BLOCK)
        v = np.frombuffer(b, dtype="<f4").copy()
        if prev is None:
            print("k%-3d t=%.2f  mean %.5f std %.5f  seg6 %s"
                  % (k, time.time() - t0, float(np.nanmean(v)), float(np.nanstd(v)),
                     [round(float(np.nanmean(v[i * 168:(i + 1) * 168])), 3)
                      for i in range(6)]))
        else:
            d = int((~((prev == v) | (np.isnan(prev) & np.isnan(v)))).sum())
            print("k%-3d t=%.2f  chg %4d  mean %.5f std %.5f  v[:4] %s"
                  % (k, time.time() - t0, d, float(np.nanmean(v)),
                     float(np.nanstd(v)), np.round(v[:4], 3).tolist()))
        prev = v
        time.sleep(a.gap)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--watch", default="")
    ap.add_argument("--gap", type=float, default=0.12)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--min-mb", type=float, default=8.0)
    ap.add_argument("--max-mb", type=float, default=400.0)
    ap.add_argument("--per-seg", type=int, default=40)
    ap.add_argument("--min-chg", type=int, default=40)
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    if a.watch:
        return cmd_watch(a)
    return cmd_scan(a)


if __name__ == "__main__":
    sys.exit(main())
