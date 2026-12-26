#!/usr/bin/env python
"""nn_hold.py —— 蹲守 + 采集：先挂上，再让用户点「出战」，缓冲一出现立刻按帧采

## 为什么这么设计（用户 2026-11-05 21:41 的提醒）

> 你读图片也太慢了，等你读完战斗都结束了，不然这样，你准备好了我帮你点出战，然后你开始扫

对。战斗只有 60~100 秒，而一次全段扫描要 40~180 秒，注定扫不完。
所以流程反过来：**先挂监听，再开打**。

挂上之后做三件事：
  1. 每 0.4 s 探一次「已知起点族」是否活（便宜，只读 3078 float）；
  2. 一旦活，立刻按 10 Hz 连采 n 帧（每帧 3078 float ≈ 12 KB，一次 RPC）；
  3. 采完落盘 `data/nn_hold_<ts>.npz`，供离线做语义反推。

## 与 nn_grab.py 的区别

`nn_grab.py --wait` 只探两个**硬编码起点**；本脚本额外做「起点族扩展」：
已知 buffer 起点与它的 3×1008 分块在不同局里会漂移几十~几千字节，
所以在每个已知起点 ±0x20000 内用「低开销滑窗」找真起点，命中后记住偏移，
下一局直接用「上一局偏移 ±0x20000」重试。

## 用法

    py nn_hold.py --secs 300 --n 300 --hz 10
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread       # noqa: E402
import nn_hook as H  # noqa: E402

RUN = 3078
WIN = 1008
SEG_LO = 0x7362c4773000
SEG_HI = 0x7362cb58c000
HINTS = [0x7362c765f848, 0x7362c8b72828]
SPREAD = 0x20000
DATA = os.path.join(HERE, "..", "data")
CACHE = os.path.join(HERE, "..", "models", "nn_hold.json")


def win(rd, ad):
    b = rd.block_bin(ad, RUN * 4)
    if not b or len(b) != RUN * 4:
        return None
    return np.frombuffer(b, dtype="<f4").copy()


def score(v):
    """活缓冲打分：返回 (ok, why, chg 用外部算)。"""
    if v is None:
        return False, "不可读"
    fin = float(np.isfinite(v).mean())
    if fin < 0.999:
        return False, "fin %.3f" % fin
    mu = float(np.nanmean(v))
    sd = float(np.nanstd(v))
    if abs(mu) >= 1.0:
        return False, "mean %.2f" % mu
    if not (0.02 < sd < 0.60):
        return False, "std %.4f" % sd
    return True, "mean %.4f std %.4f" % (mu, sd)


def probe(rd, ad, wait=0.08):
    a = win(rd, ad)
    ok, why = score(a)
    if not ok:
        return False, why, None
    time.sleep(wait)
    b = win(rd, ad)
    ok2, why2 = score(b)
    if not ok2:
        return False, why2, None
    chg = int((~((a == b) | (np.isnan(a) & np.isnan(b)))).sum())
    if chg < 150:
        return False, "chg %d" % chg, None
    return True, "chg %d %s" % (chg, why2), b


def find_near(rd, hint):
    """在 hint ±SPREAD 内粗扫（步长 64 float），找第一个合格起点。"""
    lo = hint - SPREAD
    span = SPREAD * 2 + RUN * 4
    try:
        b = rd.block_bin(lo, span)
    except Exception:
        return None
    if not b or len(b) != span:
        return None
    v = np.frombuffer(b, dtype="<f4")
    good = np.isfinite(v) & (np.abs(v) < 1.5)
    # 找连续 good 长度 >= RUN 的起点
    need = WIN
    run = 0
    for i in range(v.size):
        if good[i]:
            run += 1
            if run == need:
                st = i - need + 1
                return lo + st * 4
        else:
            run = 0
    return None


def cmd_hold(a):
    rd = nrtread.open_reader()
    try:
        import relaunch as R
        pid = int(R.pid())
    except Exception:
        pid = -1
    hints = list(HINTS)
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
            for x in d.get("hints", []):
                hints.append(int(x, 16))
        except Exception:
            pass
    print("[hold] pid=%s  hints=%s" % (pid, [hex(h) for h in hints]))
    print("[hold] 蹲守 %.0fs（现在就点出战，越快越好）" % a.secs)
    t0 = time.time()
    hit, why = None, ""
    while time.time() - t0 < a.secs:
        for h in hints[:12]:
            ok, w, buf = probe(rd, h)
            if ok:
                hit, why = h, w
                print("[hold] ★ %#x 活  %s  (t=%.1fs)" % (h, w, time.time() - t0))
                break
        if hit:
            break
        time.sleep(0.35)
    if not hit:
        print("[hold] 未发现活缓冲（%.0fs）" % (time.time() - t0))
        return 2

    frames = []
    t1 = time.time()
    for k in range(a.n):
        b = win(rd, hit)
        if b is not None:
            frames.append(b)
        if k % 25 == 0:
            extra = ""
            if frames and len(frames) > 1:
                extra = " chg %d" % int((~((frames[0] == frames[-1])
                                           | (np.isnan(frames[0])
                                              & np.isnan(frames[-1])))).sum())
            print("  %3d/%d t=%.1fs%s" % (k, a.n, time.time() - t1, extra))
        time.sleep(1.0 / a.hz)
        if time.time() - t1 > a.max_secs:
            print("  到时限 %.0fs，停" % a.max_secs)
            break
    if not frames:
        print("[hold] 零帧")
        return 3
    A = np.stack(frames)
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_hold_%d.npz" % int(time.time()))
    np.savez_compressed(out, F=A, addr=hit, pid=pid, t=time.time())
    json.dump(dict(hints=["0x%x" % hit] + ["0x%x" % h for h in hints[:12]],
                   addr="0x%x" % hit, pid=pid, n=int(A.shape[0]), npz=out,
                   t=time.time()),
              open(CACHE, "w", encoding="utf-8"), indent=1)
    print("[hold] 落盘 %s  shape=%s" % (out, A.shape))
    v = A[-1]
    print("[hold] 末帧 mean %.5f std %.5f rng [%.3f, %.3f]"
          % (float(np.nanmean(v)), float(np.nanstd(v)),
             float(np.nanmin(v)), float(np.nanmax(v))))
    for i in range(3):
        w = v[i * WIN:(i + 1) * WIN]
        print("   blk%d mean %8.4f std %.4f" % (i, float(np.nanmean(w)),
                                                float(np.nanstd(w))))
    if A.shape[0] > 3:
        chg = [(~((A[0] == A[k]) | (np.isnan(A[0]) & np.isnan(A[k])))).sum()
               for k in range(min(8, A.shape[0]))]
        print("[hold] 相对首帧变化维:", [int(c) for c in chg])
    return 0


def cmd_find(a):
    rd = nrtread.open_reader()
    for h in HINTS:
        st = find_near(rd, h)
        print("[find] hint %#x -> %s" % (h, ("0x%x" % st) if st else "未找到"))
        if st:
            ok, why, _ = probe(rd, st)
            print("       %s  %s" % ("活" if ok else "死", why))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hold", action="store_true")
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--secs", type=float, default=300.0)
    ap.add_argument("--max-secs", type=float, default=170.0)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--hz", type=float, default=10.0)
    a = ap.parse_args()
    if a.find:
        return cmd_find(a)
    return cmd_hold(a)


if __name__ == "__main__":
    sys.exit(main())
