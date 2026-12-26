#!/usr/bin/env python
"""nn_battle.py —— 实战内 15 秒抓 `state_normalized` 输入缓冲（只扫一个段）

## 教训（2026-11-05 21:41 用户提醒 + 当晚两次实测）

> 你读图片也太慢了，等你读完战斗都结束了

两次实测都印证：全进程扫（1860 MB）要 186 s，战斗只有 90~120 s，**注定扫不完**。
而实际上缓冲只在**一个段**里（两次都落在 `0x7362c7xxxxxx`）：

    实战    RUN 0x7362c765f848..0x7362c766285c   len 3078
    训练场  RUN 0x7362c8b72828..0x7362c8b7585c   len 3078

所以正确做法：
  1. 只读那一个段（113.9 MB，60 MB/s → **约 2 s**）；
  2. 0.25 s 后再读一次；
  3. 只算差分、找 ≥800 长的连续变化 run（**不做卷积**，卷积是 186 s 的真正元凶）；
  4. 对每个 run 做 3 拍判活，通过就按 10 Hz 采样落盘。

全程 ~15 s，留足战斗时间做「扰动实验」。

## 用法

    py nn_battle.py --go            # 一次扫描 + 采样（进战斗后立刻跑）
    py nn_battle.py --go --n 400    # 多采几帧
    py nn_battle.py --at 0xADDR --n 200   # 已知地址直接采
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

RUN = 3078
WIN = 1008
MAXB = 256 * 1024
DATA = os.path.join(HERE, "..", "data")
CACHE = os.path.join(HERE, "..", "models", "nn_battle.json")

# 缓冲出现过的段（按实测顺序，先试最近的）
SEGS = [
    (0x7362c43b1000, 0x7362cb58c000),   # 实战 / 训练场都命中过
    (0x7362b0d0c000, 0x7362b9d0c000),   # 2026-11-05 21:41 另一个长 run 所在
]


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        b = rd.block_bin(lo + cur, ln)
        if not b or len(b) != ln:
            # 未映射空洞：填 0，继续读（不能整段放弃）
            cur += ln
            continue
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def runs_of(A, B, lo, min_len=800):
    d = (~((A == B) | (np.isnan(A) & np.isnan(B))))
    if not d.any():
        return []
    idx = np.nonzero(d)[0]
    brk = np.nonzero(np.diff(idx) > 2)[0]
    st = np.concatenate(([0], brk + 1))
    en = np.concatenate((brk, [idx.size - 1]))
    out = []
    for s, e in zip(st, en):
        a0, a1 = int(idx[s]), int(idx[e])
        if a1 - a0 + 1 < min_len:
            continue
        w = B[a0:a1 + 1]
        if float(np.isfinite(w).mean()) < 0.999:
            continue
        mu, sd = float(np.nanmean(w)), float(np.nanstd(w))
        if abs(mu) >= 1.0 or not (0.02 < sd < 0.60):
            continue
        out.append((lo + a0 * 4, lo + a1 * 4, a1 - a0 + 1, mu, sd,
                    float(np.nanmin(w)), float(np.nanmax(w))))
    out.sort(key=lambda r: -r[2])
    return out


def win(rd, ad, n=RUN):
    b = rd.block_bin(ad, n * 4)
    if not b or len(b) != n * 4:
        return None
    return np.frombuffer(b, dtype="<f4").copy()


def probe(rd, ad, wait=0.09, min_chg=150):
    a = win(rd, ad)
    if a is None:
        return False, "不可读", None
    if float(np.isfinite(a).mean()) < 0.999:
        return False, "NaN/Inf", None
    if abs(float(np.nanmean(a))) >= 1.0 or not (0.02 < float(np.nanstd(a)) < 0.60):
        return False, "值域不合格", None
    time.sleep(wait)
    b = win(rd, ad)
    if b is None:
        return False, "第二拍不可读", None
    chg = int((~((a == b) | (np.isnan(a) & np.isnan(b)))).sum())
    if chg < min_chg:
        return False, "chg %d" % chg, None
    return True, "chg %d std %.4f" % (chg, float(np.nanstd(b))), b


def sample(rd, ad, n, hz, max_secs):
    frames, series = [], []
    t0 = time.time()
    for k in range(n):
        b = win(rd, ad)
        if b is not None:
            frames.append(b)
            series.append(time.time() - t0)
        time.sleep(1.0 / hz)
        if time.time() - t0 > max_secs:
            break
    return frames, series


def report(ad, A, out, pid):
    print("[battle] 落盘 %s  shape=%s" % (out, A.shape))
    v = A[-1]
    print("[battle] 末帧 mean %.5f std %.5f rng [%.3f, %.3f]"
          % (float(np.nanmean(v)), float(np.nanstd(v)),
             float(np.nanmin(v)), float(np.nanmax(v))))
    for i in range(min(3, RUN // WIN)):
        w = v[i * WIN:(i + 1) * WIN]
        print("   blk%d mean %8.4f std %.4f" % (i, float(np.nanmean(w)),
                                                float(np.nanstd(w))))
    if A.shape[0] > 2:
        chg = [(~((A[0] == A[k]) | (np.isnan(A[0]) & np.isnan(A[k])))).sum()
               for k in range(min(10, A.shape[0]))]
        print("[battle] 相对首帧变化维:", [int(c) for c in chg])
    json.dump(dict(addr="0x%x" % ad, pid=pid, n=int(A.shape[0]), npz=out,
                   t=time.time()),
              open(CACHE, "w", encoding="utf-8"), indent=1)


def cmd_go(a):
    rd = nrtread.open_reader()
    try:
        import relaunch as R
        pid = int(R.pid())
    except Exception:
        pid = -1
    t0 = time.time()
    found = []
    for si, (lo, hi) in enumerate(SEGS):
        A = readseg(rd, lo, hi)
        time.sleep(0.25)
        B = readseg(rd, lo, hi)
        rs = runs_of(A, B, lo)
        print("[battle] 段%d %#x %5.1fMB  长 run %d  (t=%.1fs)"
              % (si, lo, (hi - lo) / 1048576.0, len(rs), time.time() - t0))
        for r in rs[:6]:
            print("   RUN %#018x..%#018x len %5d mean %8.4f std %.4f rng [%.3f, %.3f]"
                  % r)
            found.append(r[0])
        if found:
            break
    if not found:
        print("[battle] 没有活缓冲（战斗没开始？或这局换了段）")
        return 2

    hit = None
    for ad in found:
        ok, why, _ = probe(rd, ad)
        print("[battle] 判活 %#x  %s  %s" % (ad, "★活" if ok else "死", why))
        if ok:
            hit = ad
            break
    if not hit:
        print("[battle] 候选全部判死")
        return 3

    frames, series = sample(rd, hit, a.n, a.hz, a.max_secs)
    if not frames:
        print("[battle] 零帧")
        return 4
    A = np.stack(frames)
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_battle_%d.npz" % int(time.time()))
    np.savez_compressed(out, F=A, t=np.array(series), addr=hit, pid=pid,
                        t0=time.time())
    report(hit, A, out, pid)
    print("[battle] 总耗时 %.1fs" % (time.time() - t0))
    return 0


def cmd_at(a):
    rd = nrtread.open_reader()
    ad = int(a.at, 16)
    ok, why, _ = probe(rd, ad)
    print("[battle] %#x  %s  %s" % (ad, "★活" if ok else "死", why))
    if not ok:
        return 2
    frames, series = sample(rd, ad, a.n, a.hz, a.max_secs)
    A = np.stack(frames)
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "nn_battle_%d.npz" % int(time.time()))
    np.savez_compressed(out, F=A, t=np.array(series), addr=ad, t0=time.time())
    report(ad, A, out, -1)
    return 0


def cmd_loop(a):
    """循环快速扫，直到抓到活缓冲再采样。

    单轮 ~8 s（两个段各 3.7 s），所以战斗一开始最多 8 s 就能命中，
    之后还有 80~100 s 可以采样 + 做扰动实验。
    """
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
        t0 = time.time()
        found = []
        for si, (lo, hi) in enumerate(SEGS):
            A = readseg(rd, lo, hi)
            time.sleep(0.22)
            B = readseg(rd, lo, hi)
            rs = runs_of(A, B, lo)
            if rs:
                print("[loop] 轮%d 段%d 长 run %d (t=%.1fs)"
                      % (rnd, si, len(rs), time.time() - t0))
                for r in rs[:8]:
                    print("   RUN %#018x..%#018x len %5d mean %8.4f std %.4f rng [%.3f, %.3f]"
                          % r)
                    found.append(r[0])
                break
        if found:
            hit = None
            for ad in found:
                ok, why, _ = probe(rd, ad)
                print("[loop] 判活 %#x  %s  %s" % (ad, "★活" if ok else "死", why))
                if ok:
                    hit = ad
                    break
            if hit:
                frames, series = sample(rd, hit, a.n, a.hz, a.max_secs)
                if frames:
                    Amat = np.stack(frames)
                    os.makedirs(DATA, exist_ok=True)
                    out = os.path.join(DATA, "nn_battle_%d.npz" % int(time.time()))
                    np.savez_compressed(out, F=Amat, t=np.array(series),
                                        addr=hit, pid=pid, t0=time.time())
                    report(hit, Amat, out, pid)
                    print("[loop] 总耗时 %.1fs / 轮 %d" % (time.time() - t_start, rnd))
                    return 0
                print("[loop] 采样为空，继续轮")
        time.sleep(1.2)
    print("[loop] %.0fs 内未抓到活缓冲（%d 轮）" % (time.time() - t_start, rnd))
    return 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--at", default="")
    ap.add_argument("--secs", type=float, default=300.0)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--max-secs", type=float, default=120.0)
    a = ap.parse_args()
    if a.at:
        return cmd_at(a)
    if a.loop:
        return cmd_loop(a)
    return cmd_go(a)


if __name__ == "__main__":
    sys.exit(main())
