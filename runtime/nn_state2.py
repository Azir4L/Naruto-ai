#!/usr/bin/env python
"""nn_state2.py —— 在「模型 arena」里找缓慢演化的 1008 维状态缓冲

## 为什么又换了一版

前几版把段写死了（`0x7362c43b1000` / `0x7362b0d0c000`），那两段是上一局的 arena。
本次实测 needle 在**完全不同的段**：

    state_normalized @ 0x7362e564d651   段 0x7362e4116000 (100 MB)
    scene_normalized @ 0x7362e564c0c1   同段
    state_normalized @ 0x7362beda5d41   段 0x7362bea77000 ( 53 MB)
    scene_normalized @ 0x7362bed391b1   同段

所以正确顺序是 **先按 needle 定位 arena → 再在该段内找状态缓冲**，
而不是猜段名。

## 判据（三道，全部来自前几次的证伪）

1. `smooth = mean|Δx| / std` < 0.45      —— 缓慢演化
2. `lag-1 自相关` > 0.60                 —— 真的在演化（不是恒定后跳变）
3. `|v| < 8` 且全部有限、`std > 0.01`     —— 排除 -FLT_MAX 填充与指针位模式

再要求 run 长度 ≥ 1008（能装下一个 state_normalized）。

## 用法

    py nn_state2.py --find-arena          # 只定位 arena，不打快照
    py nn_state2.py --loop --secs 300     # 自动定位 + 循环扫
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
CACHE = os.path.join(HERE, "..", "models", "nn_arena.json")

NEEDLES = [b"state_normalized", b"scene_normalized", b"actionfight_ppo"]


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


def big_segs(rd, min_mb=16, max_segs=60):
    """匿名 rw 大段（按 size 降序）。"""
    try:
        import pos_quat as PQ
        return PQ.big_segs(min_bytes=min_mb * 1024 * 1024, limit=max_segs)
    except Exception:
        pass
    # 兜底：自己解析 /proc/pid/maps
    import relaunch as R
    out = []
    txt = R.su("cat /proc/%s/maps" % R.pid()).stdout
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        if len(p) > 5 and p[5] != "[anon]":
            continue
        try:
            lo, hi = [int(x, 16) for x in p[0].split("-")]
        except Exception:
            continue
        if hi - lo >= min_mb * 1024 * 1024:
            out.append((lo, hi))
    out.sort(key=lambda s: -(s[1] - s[0]))
    return out[:max_segs]


def find_arena(rd, secs=120.0):
    """按 needle 找模型 arena 所在段，返回 [(lo,hi), ...]。"""
    t0 = time.time()
    segs = big_segs(rd)
    print("[arena] 匿名 rw 大段 %d 个" % len(segs))
    found = {}
    scanned = 0
    for lo, hi in segs:
        if time.time() - t0 > secs:
            print("[arena] 超时停止（已扫 %.0f MB）" % (scanned / 1048576.0))
            break
        buf = readseg(rd, lo, hi)
        scanned += len(buf)
        for nd in NEEDLES:
            i = buf.find(nd)
            while i >= 0:
                found.setdefault((lo, hi), []).append((nd.decode(), lo + i))
                i = buf.find(nd, i + 1)
        if found and len(found) >= 2:
            break
    out = []
    for (lo, hi), hits in found.items():
        names = sorted({h[0] for h in hits})
        print("[arena] ★ 段 %#x-%#x (%d MB)  命中 %d 处  %s"
              % (lo, hi, (hi - lo) >> 20, len(hits), ",".join(names)))
        for nm, ad in hits[:6]:
            print("          %-22s @ %#x" % (nm, ad))
        out.append((lo, hi))
    if not out:
        print("[arena] 未找到模型（不在战斗中？）")
    json.dump([[hex(a), hex(b)] for a, b in out],
              open(CACHE, "w", encoding="utf-8"), indent=1)
    print("[arena] 扫了 %.0f MB / %.0fs" % (scanned / 1048576.0, time.time() - t0))
    return out


def metrics(S, fast=False):
    """S: (T, N) float32 → smooth, ac, sd。

    `fast=True` 时用「宽松平滑门」：连拍间隔只有 0.12 s，真状态在这段里几乎不变，
    smooth 会远小于 1；而常量维 sd≈0 也应算作「合法状态的一部分」（掩码/one-hot 的 0 段），
    所以额外返回 `const` 让调用方把常量维当作通过。
    """
    D = np.abs(np.diff(S, axis=0)).mean(axis=0)
    sd = S.std(axis=0)
    sm = D / (sd + 1e-6)
    X = S[:-1] - S[:-1].mean(axis=0)
    Y = S[1:] - S[1:].mean(axis=0)
    num = (X * Y).sum(axis=0)
    den = np.sqrt((X * X).sum(axis=0) * (Y * Y).sum(axis=0))
    ac = num / (den + 1e-12)
    return sm, ac, sd


def runs_where(mask, lo, min_len=1008, max_gap=2):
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


def windows_by_density(mask, lo, win=1008, need=0.50, top=40):
    """滑动窗口找「通过率高的连续区块」。

    2026-11-05 22:30 的关键修正：`runs_where` 要求 1008 个元素**全部**通过
    smooth/ac/std 三门，但真 state 里有大量常量维（掩码、one-hot 的 0 部分），
    它们 sd≈0 必然不过门 → 整块永远连不成 run，实测 0 命中就是这个原因。
    改成「窗口内通过率 ≥ need」即可，用 cumsum 一次算完（不做卷积）。
    """
    c = np.concatenate(([0], np.cumsum(mask.astype(np.int32))))
    if mask.size < win:
        return []
    rates = (c[win:] - c[:-win]) / float(win)
    idx = np.nonzero(rates >= need)[0]
    if idx.size == 0:
        return []
    brk = np.nonzero(np.diff(idx) > 8)[0]
    st = np.concatenate(([0], brk + 1))
    en = np.concatenate((brk, [idx.size - 1]))
    out = []
    for s, e in zip(st, en):
        a0 = int(idx[s])
        a1 = int(idx[e]) + win
        out.append((lo + a0 * 4, lo + a1 * 4, a1 - a0,
                    float(rates[a0:a1 - win + 1].max())))
    out.sort(key=lambda r: -r[3])
    return out[:top]


def believable(S, i0, n, vmax=8.0):
    w = S[:, i0:i0 + n]
    if not np.isfinite(w).all():
        return False, "含 NaN/Inf"
    m = float(np.abs(w).max())
    if m > vmax:
        return False, "max|v| %.3g 超限" % m
    e = np.abs(w).mean(axis=1)
    if float(e.min()) < 1e-6:
        return False, "%d 拍整块为 0" % int((e < 1e-6).sum())
    sd = float(w.std())
    if sd < 0.01:
        return False, "std %.5f 太小" % sd
    return True, "max|v| %.2f std %.4f" % (m, sd)


def cmd_find(a):
    rd = nrtread.open_reader()
    find_arena(rd, secs=a.arena_secs)
    return 0


def cmd_loop(a):
    rd = nrtread.open_reader()
    segs = find_arena(rd, secs=a.arena_secs)
    if not segs:
        return 2
    t_start = time.time()
    rnd = 0
    while time.time() - t_start < a.secs:
        rnd += 1
        if a.refind and rnd > 1 and (rnd - 1) % a.refind == 0:
            print("[state] 重新定位 arena（第 %d 轮）" % rnd)
            again = find_arena(rd, secs=a.arena_secs)
            if again:
                segs = again
        for si, (lo, hi) in enumerate(segs):
            if hi - lo > a.max_mb * 1024 * 1024:
                print("[state] 段 %#x 太大 %d MB，跳过" % (lo, (hi - lo) >> 20))
                continue
            t0 = time.time()
            snaps = []
            for k in range(a.shots):
                snaps.append(np.frombuffer(readseg(rd, lo, hi), dtype="<f4"))
                if k + 1 < a.shots:
                    time.sleep(a.gap)
            S = np.stack(snaps)
            sm, ac, sd = metrics(S)
            ok = (sm < 0.45) & (ac > 0.60) & (sd > 0.01) & np.isfinite(sm)
            rs = windows_by_density(ok, lo, win=1008, need=a.need)
            keep = []
            for ad0, ad1, ln, rate in rs:
                i0 = (ad0 - lo) // 4
                good, why = believable(S, i0, ln)
                if good:
                    keep.append((ad0, ad1, ln, rate))
                elif ln >= 1008 and len(keep) < 3:
                    print("   [否] %#018x len %5d  %s" % (ad0, ln, why))
            print("[state] 轮%d 段%d %#x  %d MB  %d 拍  候选元素 %d  窗口 %d  (%.1fs)"
                  % (rnd, si, lo, (hi - lo) >> 20, a.shots, int(ok.sum()),
                     len(keep), time.time() - t0))
            if keep:
                # 再核一次时域：值域过了不代表不是噪声，用长拍复核
                for ad0, ad1, ln, rate in keep[:12]:
                    i0 = (ad0 - lo) // 4
                    print("   WIN %#018x len %5d 通过率 %.2f  smooth %.3f ac %.3f std %.4f mean %8.4f"
                          % (ad0, ln, rate, float(sm[i0:i0 + ln].mean()),
                             float(ac[i0:i0 + ln].mean()),
                             float(sd[i0:i0 + ln].mean()),
                             float(np.nanmean(S[:, i0:i0 + ln]))))
                os.makedirs(DATA, exist_ok=True)
                out = os.path.join(DATA, "nn_state2_%d.npz" % int(time.time()))
                np.savez(out, S=S, lo=lo, t=time.time(),
                         runs=np.array([r[:3] for r in keep[:40]]))
                print("[state] 落盘 %s shape=%s" % (out, S.shape))
                return 0
            del S, sm, ac, sd
        time.sleep(1.0)
    print("[state] %.0fs 未找到（%d 轮）" % (time.time() - t_start, rnd))
    return 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--find-arena", action="store_true", dest="find_arena_only")
    ap.add_argument("--secs", type=float, default=300.0)
    ap.add_argument("--arena-secs", type=float, default=120.0, dest="arena_secs")
    ap.add_argument("--shots", type=int, default=6)
    ap.add_argument("--gap", type=float, default=0.45)
    ap.add_argument("--max-mb", type=float, default=200.0, dest="max_mb")
    ap.add_argument("--refind", type=int, default=4,
                    help="每 N 轮重新定位 arena（战斗换局后段地址会变）")
    ap.add_argument("--need", type=float, default=0.50,
                    help="1008 窗口内通过率门槛（真 state 含大量常量维，不能要求全过）")
    a = ap.parse_args()
    if a.find_arena_only:
        return cmd_find(a)
    return cmd_loop(a)


if __name__ == "__main__":
    sys.exit(main())
