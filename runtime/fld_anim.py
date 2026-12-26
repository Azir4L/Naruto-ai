#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fld_anim.py —— 按「时间形状」抓动画/硬直/计时类字段（不是按值，不是按两拍差分）

为什么换判据
------------
之前所有找字段的尝试都用「值」或「两拍差分」当判据，全灭：

  * 按值搜（`== 100.0` 哨兵 / `cur==max` / 某三元组）→ 几十万假阳性或 0
  * 两拍差分（快照 A / 快照 B）→ 只抓得到「被整块重写」的瞬态，抓不到连续量

但**动画类字段的时间形状是独一无二的**：

    cur_frame    : 0 → 1 → 2 → … → N → 0        （严格单调爬升后归零）
    stun_frame   : 12 → 11 → … → 0               （严格单调递减到 0）
    cd           : 12.0 → 11.0 → … → 0 → 100.0   （递减后跳到哨兵）
    remain_frame : N → … → 0                      （递减）

这类「**连续 ≥3 拍同向变化 + 单调性 + 之后复位**」的形状，在内存里极少见
（绝大多数槽位是常量、指针、或抖动的时钟镜像）。所以本次判据是**形状**，
不是值域。

缺的维度正是这些
----------------
`train/layer_eval.py` 测出模型最弱的类：`19 c2a 0.141 / 11 skill2 0.312 /
17 c1a 0.364 / 16 scroll 0.385` —— 全是「时机相关」的招。它们需要的不是更多
位置精度，而是「我现在能不能动 / 我的招打到第几帧 / 对手还在不在硬直」。
这三件事对应 `state_schema.json` 里 `FighterState` 的
`cur_skill(#39) / stun_frame(#19) / can_be_move(#49) / is_free(#17)`。

用法
----
    py runtime/fld_anim.py --act 10 --span 0x8000
    py runtime/fld_anim.py --act 9  --span 0x20000 --hz 25 --dur 3.0
    py runtime/fld_anim.py --act 10 --side opp     # 以敌方表为窗口中心

判据（列出的每一行都满足）
--------------------------
1. 触发后（t>=t0）出现的差异大于触发前（噪声底）的 3 倍
2. 存在 >=3 个连续采样的同向变化（单调 run）
3. 值域合理：|v| < 1e6，非 NaN/Inf
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np                    # noqa: E402
import nrtread as NR                  # noqa: E402
import htable as HT                   # noqa: E402
import nrtnet as NET                  # noqa: E402

ROOT = os.path.dirname(HERE)
MAXB = 256 * 1024


def open_reader():
    NR.reset_reader()
    return NR.Reader()


def read_win(rd, lo, hi):
    parts, cur = [], lo
    while cur < hi:
        ln = min(MAXB, hi - cur)
        try:
            parts.append(rd.block_bin(cur, ln))
        except Exception:
            parts.append(b"\x00" * ln)
        cur += ln
    buf = b"".join(parts)
    n = (len(buf) // 4) * 4
    f = np.frombuffer(buf[:n], dtype=np.float32).copy()
    i = np.frombuffer(buf[:n], dtype=np.int32).copy()
    return f, i


def monotonic_runs(col, min_len=3):
    """返回该列里最长的同向连续变化长度（正=递增，负=递减）。"""
    d = np.diff(col)
    if d.size == 0:
        return 0
    best, cur, sign = 0, 0, 0
    for x in d:
        if x > 0:
            s = 1
        elif x < 0:
            s = -1
        else:
            s, cur = 0, 0
            continue
        if s == sign:
            cur += 1
        else:
            sign, cur = s, 1
        if cur > best:
            best = cur
    return best


def analyze(traces, t_trig):
    """traces: (S, D) 二维数组（S 采样数，D 偏移数）。返回候选表。"""
    S, D = traces.shape
    pre = traces[:t_trig]
    post = traces[t_trig:]
    if pre.shape[0] < 3 or post.shape[0] < 6:
        return []
    pre_std = np.nanstd(pre, axis=0)
    pre_rng = np.nanmax(pre, axis=0) - np.nanmin(pre, axis=0)
    post_rng = np.nanmax(post, axis=0) - np.nanmin(post, axis=0)

    with np.errstate(invalid="ignore"):
        quiet = np.isfinite(pre_rng) & (pre_rng <= max(1e-6, np.median(pre_rng) * 2 + 1e-6))
        moved = np.isfinite(post_rng) & (post_rng > np.maximum(pre_rng * 3.0, 1e-4))
        cand = np.nonzero(quiet & moved)[0]

    out = []
    for c in cand:
        col = traces[t_trig - 1:, c]
        if not np.all(np.isfinite(col)):
            continue
        if np.nanmax(np.abs(col)) > 1e6:
            continue
        run = monotonic_runs(col.astype(np.float64), 3)
        if run < 3:
            continue
        out.append((int(c), int(run), float(col[0]), float(col[-1]),
                    float(np.nanmax(col)), float(np.nanmin(col))))
    out.sort(key=lambda t: (-t[1], -abs(t[3] - t[2])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--side", choices=["self", "opp"], default="self")
    ap.add_argument("--around", default="")
    ap.add_argument("--span", default="0x8000")
    ap.add_argument("--hz", type=float, default=25.0)
    ap.add_argument("--dur", type=float, default=3.0)
    ap.add_argument("--pre", type=float, default=0.5, help="触发前采多久")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--json", default=os.path.join(ROOT, "models", "anim_field.json"))
    a = ap.parse_args()

    side = HT.load_side()
    center = int(a.around, 16) if a.around else int(side[a.side])
    span = int(a.span, 16)
    lo, hi = max(0, center - span), center + span
    D = (hi - lo) // 4

    rd = open_reader()
    print("[anim] pid=%s  side=%s 中心=0x%x  窗口 %.1f KB = %d 个 4B 槽"
          % (rd.pid(), a.side, center, (hi - lo) / 1024.0, D))
    print("[anim] 采样 %.0f Hz × %.1f s（触发前 %.1f s）；act1 %d"
          % (a.hz, a.pre + a.dur, a.pre, a.act))

    act = NET.ActClient()
    dt = 1.0 / a.hz
    n_pre = int(a.pre * a.hz)
    n_post = int(a.dur * a.hz)

    ftrace = np.zeros((n_pre + n_post, D), dtype=np.float32)
    itrace = np.zeros((n_pre + n_post, D), dtype=np.int32)

    for k in range(n_pre + n_post):
        if k == n_pre:
            act.send("act1 %d" % a.act)
        f, i = read_win(rd, lo, hi)
        if f.size >= D:
            ftrace[k] = f[:D]
            itrace[k] = i[:D]
        time.sleep(dt)
    act.close()
    print("[anim] 采完 %d 拍" % (n_pre + n_post))

    for name, tr in (("float32", ftrace), ("int32", itrace)):
        print("\n[anim] ===== %s =====" % name)
        res = analyze(tr, n_pre)
        print("[anim] 通过形状判据的槽位 %d 个（触发前安静 + 触发后动 + 单调 run>=3）"
              % len(res))
        for c, run, v0, v1, vmax, vmin in res[: a.top]:
            print("   +0x%-6x  run=%-2d  %12.4f → %12.4f   [min %12.4f  max %12.4f]"
                  % (c * 4, run, v0, v1, vmin, vmax))
        if not res:
            print("   （0 个）")

    # ------------------------------------------------------ 落盘
    payload = {"pid": int(rd.pid()) if rd.pid() else None,
               "act": a.act, "side": a.side, "center": "0x%x" % center,
               "window": ["0x%x" % lo, "0x%x" % hi], "hz": a.hz,
               "pre_samples": n_pre, "ts": time.time(),
               "float_hits": [{"off": c * 4, "run": r, "first": v0, "last": v1}
                              for c, r, v0, v1, _, _ in analyze(ftrace, n_pre)],
               "int_hits": [{"off": c * 4, "run": r, "first": v0, "last": v1}
                            for c, r, v0, v1, _, _ in analyze(itrace, n_pre)]}
    with open(a.json, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=1)
    print("\n[anim] 落盘 %s" % a.json)
    np.save(os.path.join(ROOT, "models", "anim_trace.npy"), ftrace)


if __name__ == "__main__":
    main()
