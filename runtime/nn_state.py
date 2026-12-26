#!/usr/bin/env python
"""nn_state.py —— 用「时间平滑度」而非「有没有变化」来找真状态缓冲

## 为什么换判据（2026-11-05 22:00，第 2 次实战采样证伪之后）

上一版判据是「finite + |mean|<1 + std∈(0.02,0.6) + 每拍变化维≥200」，
它抓到了一个 3078-float 的块，但 400 帧实测：

    lag-1 自相关  p50 = 0.012   max = 0.161   （3078 维全在白噪声区间）

真状态（血量/距离/CD/坐标）在 0.1 s 尺度上必然高度自相关。
**白噪声完美满足上一版全部三条判据** —— 判据缺的正是「时间连续性」。

## 新判据：元素级平滑度

对同一地址连拍 N 次（间隔 ~0.6 s，每次都是整个段的一次快照）：

    smooth[i] = mean_t |x[t+1,i] - x[t,i]|  /  (std_t x[:,i] + eps)

  · 白噪声        → 分子 ≈ 1.4σ，smooth ≈ 1.0~1.4
  · 缓慢变化的真值 → 分子 ≪ σ，  smooth ≈ 0.05~0.4

再找 smooth < 0.45 且长度 ≥ 300 的连续 run —— 那就是「一组缓慢演化的特征」，
与 `state_normalized` 的 1008 维块形状吻合。

## 用法

    py nn_state.py --loop --secs 420           # 循环扫，抓到就落盘
    py nn_state.py --analyze data/xxx.npz      # 离线复算（已采的快照）
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread  # noqa: E402

MAXB = 256 * 1024
DATA = os.path.join(HERE, "..", "data")
CACHE = os.path.join(HERE, "..", "models", "nn_state.json")

SEGS = [
    (0x7362c43b1000, 0x7362cb58c000),   # 113.9 MB，两次缓冲都出现在这段
    (0x7362b0d0c000, 0x7362b9d0c000),   # 144 MB 备选
]


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    miss = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            b = None
        if not b or len(b) != ln:
            miss += 1
            cur += ln
            continue
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4"), miss


def smoothness(S):
    """S: (T, N) float32 → (smooth[N], sd[N])。"""
    D = np.abs(np.diff(S, axis=0)).mean(axis=0)
    sd = S.std(axis=0)
    sm = D / (sd + 1e-6)
    return sm, sd


def autocorr(S):
    """逐元素 lag-1 自相关。真状态应在 0.6~0.999；白噪声 ≈ 0。

    `smooth` 判据的问题：一个跨拍恒定、最后突然归零的块也有 smooth≈0。
    自相关能区分「缓慢演化」与「恒定后跳变」——前者 ac 高且 std 显著。
    """
    X = S[:-1] - S[:-1].mean(axis=0)
    Y = S[1:] - S[1:].mean(axis=0)
    num = (X * Y).sum(axis=0)
    den = np.sqrt((X * X).sum(axis=0) * (Y * Y).sum(axis=0))
    return num / (den + 1e-12)


def runs_where(mask, lo, min_len=300, max_gap=4):
    idx = np.nonzero(mask)[0]
    if idx.size == 0:
        return []
    brk = np.nonzero(np.diff(idx) > max_gap)[0]
    st = np.concatenate(([0], brk + 1))
    en = np.concatenate((brk, [idx.size - 1]))
    out = []
    for s, e in zip(st, en):
        a0, a1 = int(idx[s]), int(idx[e])
        if a1 - a0 + 1 < min_len:
            continue
        out.append((lo + a0 * 4, lo + a1 * 4, a1 - a0 + 1))
    out.sort(key=lambda r: -r[2])
    return out


def believable(S, i0, n, vmax=8.0):
    """形状对了还不够：状态归一化后绝对值不该超过 vmax。

    2026-11-05 22:00 踩过两个假阳性：
      · `-1.701e38`（-FLT_MAX 填充）、`-9.2e21`（指针位模式）—— 跨拍完全不动，
        smooth≈0 完美通过平滑度判据；
      · 651 float 的 run —— 前 4 拍恒定、第 5 拍起整块归零（已释放的权重副本）。
    所以必须再叠三道门：全部有限、绝对值上限、**逐拍必须真的在变**。
    """
    w = S[:, i0:i0 + n]
    if not np.isfinite(w).all():
        return False, "含 NaN/Inf"
    m = float(np.abs(w).max())
    if m > vmax:
        return False, "max|v| %.3g 超限" % m
    # 逐拍能量：每拍必须有内容，且拍间不能恒定
    e = np.abs(w).mean(axis=1)
    if float(e.min()) < 1e-6:
        return False, "有 %d 拍整块为 0（缓冲已释放）" % int((e < 1e-6).sum())
    if float(e.max() - e.min()) < 1e-9:
        return False, "每拍能量完全相同（静态副本）"
    sd = float(w.std())
    if sd < 0.005:
        return False, "std %.5f 太小（常量填充）" % sd
    return True, "max|v| %.2f std %.4f 能量 %.4f~%.4f" % (m, sd, e.min(), e.max())


def cmd_analyze(a):
    d = np.load(a.analyze)
    S = d["S"]
    lo = int(d["lo"])
    print("[state] 快照 %s shape=%s 段 %#x" % (a.analyze, S.shape, lo))
    sm, sd = smoothness(S)
    print("[state] smooth 分位: p1 %.3f p10 %.3f p50 %.3f p90 %.3f"
          % tuple(np.percentile(sm, [1, 10, 50, 90])))
    print("[state] 平滑元素数 (smooth<0.45):", int((sm < 0.45).sum()),
          "/", sm.size)
    for th in (0.25, 0.35, 0.45, 0.60):
        rs = runs_where((sm < th) & (sd > 0.01), lo)
        print("  阈值 %.2f → run %d 个，最长 %s"
              % (th, len(rs), rs[0][2] if rs else 0))
    rs = runs_where((sm < 0.45) & (sd > 0.01), lo)
    for ad0, ad1, ln in rs[:12]:
        i0 = (ad0 - lo) // 4
        w = S[:, i0:i0 + ln]
        print("   RUN %#018x..%#018x len %5d  smooth %.3f  std %.4f  mean %8.4f"
              % (ad0, ad1, ln, float(sm[i0:i0 + ln].mean()),
                 float(sd[i0:i0 + ln].mean()), float(np.nanmean(w))))
    return 0


def cmd_loop(a):
    rd = nrtread.open_reader()
    try:
        import relaunch as R
        pid = int(R.pid())
    except Exception:
        pid = -1
    t_start = time.time()
    rnd = 0
    while time.time() - t_start < a.secs:
        rnd += 1
        for si, (lo, hi) in enumerate(SEGS):
            t0 = time.time()
            snaps = []
            for k in range(a.shots):
                A, miss = readseg(rd, lo, hi)
                snaps.append(A)
                if k == 0 and miss > 0:
                    print("[state] 段 %#x 有 %d 个不可读块" % (lo, miss))
                time.sleep(a.gap)
            S = np.stack(snaps)
            sm, sd = smoothness(S)
            ac = autocorr(S)
            # 双判据：慢变（smooth 低）+ 真的在演化（自相关高）
            ok = (sm < 0.45) & (ac > 0.60) & (sd > 0.01) & np.isfinite(sm)
            rs = runs_where(ok, lo)
            # ★ 二次过滤：形状对了还要值域可信（否则 -FLT_MAX 填充也会通过）
            keep = []
            for ad0, ad1, ln in rs:
                i0 = (ad0 - lo) // 4
                good, why = believable(S, i0, ln)
                if good:
                    keep.append((ad0, ad1, ln))
                elif len(keep) < 3 and ln >= 300:
                    print("   [否] %#018x len %5d  %s" % (ad0, ln, why))
            rs = keep
            print("[state] 轮%d 段%d %#x  拍 %d  平滑元素 %d  可信 run %d  (%.1fs)"
                  % (rnd, si, lo, a.shots, int(ok.sum()), len(rs),
                     time.time() - t0))
            if rs:
                for ad0, ad1, ln in rs[:8]:
                    i0 = (ad0 - lo) // 4
                    print("   RUN %#018x..%#018x len %5d smooth %.3f std %.4f mean %8.4f"
                          % (ad0, ad1, ln, float(sm[i0:i0 + ln].mean()),
                             float(sd[i0:i0 + ln].mean()),
                             float(np.nanmean(S[:, i0:i0 + ln]))))
                os.makedirs(DATA, exist_ok=True)
                out = os.path.join(DATA, "nn_state_%d.npz" % int(time.time()))
                np.savez(out, S=S, lo=lo, pid=pid, t=time.time(),
                         runs=np.array([r[:3] for r in rs[:40]]))
                print("[state] 落盘 %s  shape=%s" % (out, S.shape))
                json.dump(dict(npz=out, lo="0x%x" % lo, pid=pid,
                               runs=[[hex(r[0]), hex(r[1]), r[2]]
                                     for r in rs[:40]], t=time.time()),
                          open(CACHE, "w", encoding="utf-8"), indent=1)
                return 0
        time.sleep(1.0)
    print("[state] %.0fs 未找到（%d 轮）" % (time.time() - t_start, rnd))
    return 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--analyze", default="")
    ap.add_argument("--secs", type=float, default=420.0)
    ap.add_argument("--shots", type=int, default=6)
    ap.add_argument("--gap", type=float, default=0.55)
    a = ap.parse_args()
    if a.analyze:
        return cmd_analyze(a)
    return cmd_loop(a)


if __name__ == "__main__":
    sys.exit(main())
