#!/usr/bin/env python
"""nn_grab.py —— 蹲守式抓取内置 AI 的 `state_normalized` 输入缓冲

## 背景

实战里内置 AI 真的很活跃，但状态缓冲是**每局重建**的：
上一局结束时那 3078 个 float 全部归零，下一局换一批地址重新分配。

所以不能在战斗里慢慢扫 —— 必须**提前挂好监听**，一旦缓冲出现就立刻按帧采样。

## 已知结构（2026-11-05 实测两次，训练场与实战都出现）

    RUN len = 3078 float  (= 3 × 1008 + 54)
    实战    0x7362c765f848..0x7362c766285c
    训练场  0x7362c8b72828..0x7362c8b7585c
                        ↑ 同一段（0x7362c4xxxxxx-0x7362cbxxxxxx）里的稳定偏移差 0x131FE0

判据（三拍全过才认）：
  1. 窗口内 finite 比例 100%
  2. 均值 |mean| < 1.0、std ∈ (0.02, 0.60)  → 是归一化特征，不是对象指针
  3. 两拍之间**变化维 ≥ 200**（真的每帧刷新，不是静态缓存）

## 用法

    py nn_grab.py --wait --secs 240 --n 240 --hz 10
        # 挂 4 分钟；一旦发现活缓冲就开始采样 n 帧落盘

    py nn_grab.py --at 0x7362c765f848 --n 120
        # 已知地址直接采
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
SEG_LO = 0x7362c4773000     # 实战时缓冲所在段（110 MB）
SEG_HI = 0x7362cb58c000
KNOWN = [0x7362c765f848, 0x7362c8b72828]   # 实战 / 训练场各一次实测的起点
PAD = 0x8000                # 每个已知起点前后各扫 32 KB 找真起点
DATA = os.path.join(HERE, "..", "data")


def rd_win(rd, ad, n=RUN):
    b = rd.block_bin(ad, n * 4)
    if not b or len(b) != n * 4:
        return None
    return np.frombuffer(b, dtype="<f4").copy()


def alive(rd, ad):
    """三拍判活：返回 (ok, why, last_window)。"""
    a = rd_win(rd, ad)
    if a is None:
        return False, "不可读", None
    time.sleep(0.10)
    b = rd_win(rd, ad)
    if b is None:
        return False, "第二拍不可读", None
    fin = float(np.isfinite(b).mean())
    mu = float(np.nanmean(b))
    sd = float(np.nanstd(b))
    chg = int((~((a == b) | (np.isnan(a) & np.isnan(b)))).sum())
    if fin < 0.999:
        return False, "含 NaN/Inf %.3f" % fin, None
    if abs(mu) >= 1.0:
        return False, "mean %.2f 越界（对象指针区）" % mu, None
    if not (0.02 < sd < 0.60):
        return False, "std %.4f 越界" % sd, None
    if chg < 200:
        return False, "变化维仅 %d（不是活缓冲）" % chg, None
    return True, "chg %d std %.4f mean %.5f" % (chg, sd, mu), b


def find_start(rd, hint):
    """在 hint 附近找「最短可信起点」：向左扩到值不再合格处为止。"""
    lo = hint - PAD
    b = rd.block_bin(lo, PAD * 2 + RUN * 4)
    if not b:
        return hint
    v = np.frombuffer(b, dtype="<f4")
    base = hint - lo    # hint 在 v 里的下标
    good = np.isfinite(v) & (np.abs(v) < 1.5)
    # 从 base 向左走，遇到连续 64 个不合格就停
    i = base
    bad = 0
    while i > 0:
        if good[i]:
            bad = 0
        else:
            bad += 1
            if bad >= 64:
                break
        i -= 1
    return lo + (i + bad) * 4


def cmd_watch(a):
    rd = nrtread.open_reader()
    pid = int(__import__("relaunch").pid())
    print("[grab] 蹲守 pid=%s  已知起点 %s" % (pid, [hex(k) for k in KNOWN]))
    t0 = time.time()
    hit = None
    while time.time() - t0 < a.secs:
        for ad in KNOWN:
            ok, why, w = alive(rd, ad)
            if ok:
                st = find_start(rd, ad)
                print("[grab] ★ 发现活缓冲 %#x（起点校正后 %#x） %s" % (ad, st, why))
                hit = st
                break
        if hit:
            break
        time.sleep(0.5)
    if not hit:
        print("[grab] %.0fs 内未发现活缓冲" % (time.time() - t0))
        return 2
    # 采样
    frames = []
    t1 = time.time()
    for k in range(a.n):
        w = rd_win(rd, hit)
        if w is not None:
            frames.append(w)
        if k % 20 == 0:
            print("  采 %d/%d  t=%.1fs" % (k, a.n, time.time() - t1))
        time.sleep(1.0 / a.hz)
        if time.time() - t1 > a.max_secs:
            print("  到时间上限 %.0fs，停" % a.max_secs)
            break
    if not frames:
        print("[grab] 一帧都没采到")
        return 3
    A = np.stack(frames)
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_grab_%d.npz" % int(time.time()))
    np.savez_compressed(out, F=A, addr=hit, run=RUN, pid=pid, t=time.time())
    print("[grab] 落盘 %s  shape=%s" % (out, A.shape))
    json.dump(dict(addr="0x%x" % hit, pid=pid, n=int(A.shape[0]), npz=out,
                   t=time.time()),
              open(os.path.join(HERE, "..", "models", "nn_grab.json"), "w"), indent=1)
    # 结构摘要
    v = A[-1]
    print("[grab] 末帧 mean %.5f std %.5f  rng [%.3f, %.3f]"
          % (float(np.nanmean(v)), float(np.nanstd(v)),
             float(np.nanmin(v)), float(np.nanmax(v))))
    print("[grab] 3×1008 各自 mean/std：")
    for i in range(3):
        w = v[i * WIN:(i + 1) * WIN]
        print("   blk%d  mean %7.4f  std %.4f" % (i, float(np.nanmean(w)),
                                                  float(np.nanstd(w))))
    print("[grab] 每帧变化维：", [int((~((A[0] == A[k]) | (np.isnan(A[0]) & np.isnan(A[k])))).sum())
                              for k in range(min(6, A.shape[0]))])
    return 0


def cmd_at(a):
    rd = nrtread.open_reader()
    ad = int(a.at, 16)
    ok, why, w = alive(rd, ad)
    print("[grab] %#x  %s  %s" % (ad, "活" if ok else "死", why))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--at", default="")
    ap.add_argument("--secs", type=float, default=240.0)
    ap.add_argument("--max-secs", type=float, default=170.0)
    ap.add_argument("--n", type=int, default=240)
    ap.add_argument("--hz", type=float, default=10.0)
    a = ap.parse_args()
    if a.at:
        return cmd_at(a)
    return cmd_watch(a)


if __name__ == "__main__":
    sys.exit(main())
