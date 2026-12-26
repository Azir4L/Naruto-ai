#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fld_cd.py —— 用「锚点窗口 + 前后快照差分」找技能 CD 字段（可测维度扩展的第一个实例）

为什么这次有机会成
------------------
`android-game-memory-diff-scan` 里记的关键事实：本游戏的 CD 形态是

    就绪 = 100.000 哨兵  →  按下 = 满 CD 秒数（12 / 10 / 8）  →  每秒 −1  →  归零 → 回 100.0

也就是说**按下瞬间是一次 88~100 的巨大跳变**（100.0 → 12.0），而不是那种
「每秒 −1」的细微分差。之前几次失败全是去追「每秒 −1」，被判据本身的
噪声淹没了；这次直接用**大跳变**当主判据。

再叠一个之前没有的条件：**窗口不扫全进程，只扫血量表周围**。
`models/hp_side.json` 的 self/opp 就是 C++ fighter 结构体基址
（`+0x18 cur / +0x20 max`，结构指纹 `+0xf8=124238 / +0x100=256 / +0x198=1`），
它旁边的 `-0xb0 / -0xac = 100` 已经被 dump 到过 —— 正是 CD 哨兵的样子。

判据（缺一不可）
----------------
A. 窗口内某 float32：pre == 100.0（±0.01）
B. post 落在 [0, 20]（满 CD 秒数量级）
C. 差值 pre − post >= 20（大跳变，排除噪声）
D. 同一地址在第二次按下后能复现（--reps 2 时检查）

用法
----
    py runtime/fld_cd.py --act 10 --span 0x8000
    py runtime/fld_cd.py --act 10 --span 0x20000 --reps 2
    py runtime/fld_cd.py --around 0x7c0c37bbbc60 --span 0x4000
"""
import argparse
import json
import math
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np                    # noqa: E402
import nrtread as NR                  # noqa: E402
import htable as HT                   # noqa: E402
import nrtnet as NET                  # noqa: E402

ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "models", "cd_field2.json")
SENTINEL = 100.0
TOL = 0.01
MAXB = 256 * 1024


def open_reader():
    NR.reset_reader()
    return NR.Reader()


def read_window(rd, lo, hi):
    """按 MAXB 分块读 [lo, hi)，不可读块填 NaN 并记录。"""
    total = hi - lo
    parts, bad = [], 0
    cur = lo
    while cur < hi:
        ln = min(MAXB, hi - cur)
        try:
            parts.append(rd.block_bin(cur, ln))
        except Exception:
            parts.append(b"\x00" * ln)
            bad += 1
        cur += ln
    buf = b"".join(parts)
    a = np.frombuffer(buf[: (len(buf) // 4) * 4], dtype=np.float32).copy()
    return a, bad


def sentinels(rd, lo, hi):
    a, bad = read_window(rd, lo, hi)
    ok = np.isfinite(a)
    idx = np.nonzero(ok & (np.abs(a - SENTINEL) <= TOL))[0]
    return idx.astype(np.int64) * 4 + lo, bad, a


def diff_pick(addrs_pre, pre_vals, post_vals, min_drop):
    out = []
    for a, p, q in zip(addrs_pre, pre_vals, post_vals):
        if not (math.isfinite(p) and math.isfinite(q)):
            continue
        if abs(p - SENTINEL) > TOL:
            continue
        if not (0.0 <= q <= 20.0):
            continue
        if (p - q) < min_drop:
            continue
        out.append((int(a), float(p), float(q)))
    out.sort(key=lambda t: (t[2], t[0]))       # 最像 12/10/8 的排前面
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10, help="触发 CD 的动作编号")
    ap.add_argument("--around", default="", help="窗口中心地址（默认血量表 self）")
    ap.add_argument("--span", default="0x8000", help="中心前后各多少字节")
    ap.add_argument("--reps", type=int, default=1, help="重复几次（>=2 验证可复现）")
    ap.add_argument("--settle", type=float, default=0.35, help="按下后等多久再读")
    ap.add_argument("--min-drop", type=float, default=20.0)
    ap.add_argument("--max-print", type=int, default=30)
    ap.add_argument("--json", default=OUT)
    a = ap.parse_args()

    side = HT.load_side()
    pid = side.get("pid")
    if a.around:
        center = int(a.around, 16)
    else:
        center = int(side["self"])
    span = int(a.span, 16)
    lo = max(0, center - span)
    hi = center + span

    rd = open_reader()
    print("[cd] reader pid=%s  hp_side pid=%s  act=%d" % (rd.pid(), pid, a.act))
    if pid and str(rd.pid()) != str(pid):
        print("[cd] ⚠ pid 不一致，hp_side 缓存可能失效")
    print("[cd] 窗口 0x%x .. 0x%x（%d 字节，中心 0x%x）" % (lo, hi, hi - lo, center))

    act = NET.ActClient()
    rounds = []
    for rep in range(a.reps):
        t0 = time.time()
        addrs, bad, _ = sentinels(rd, lo, hi)
        t1 = time.time()
        print("\n[cd] === 第 %d 轮 ===" % (rep + 1))
        print("[cd] 快照A %.2fs，100.0 哨兵 %d 个（bad=%d）" % (t1 - t0, len(addrs), bad))
        if len(addrs) == 0:
            print("[cd] 窗口内没有 100.0 哨兵 → 这个窗口不含 CD 字段")
            break

        act.send("act1 %d" % a.act)
        time.sleep(a.settle)
        post = rd.read_f32([int(x) for x in addrs])
        pre = []
        # 读回 pre 值（快照 A 里只是地址，需要值；用 block 一次拿不方便，改逐段重算）
        a2, _ = read_window(rd, lo, hi)
        for x in addrs:
            off = (int(x) - lo) // 4
            pre.append(float(a2[off]) if 0 <= off < a2.size else float("nan"))
        t2 = time.time()
        print("[cd] 触发 %.2fs（act1 %d）→ 读回 %d 个哨兵" % (t2 - t1, a.act, len(post)))

        hits = diff_pick(addrs, pre, post, a.min_drop)
        print("[cd] 大跳变候选 %d 个" % len(hits))
        for addr, p, q in hits[: a.max_print]:
            print("   0x%-14x  %8.3f → %8.3f   Δ=%7.3f" % (addr, p, q, p - q))
        rounds.append({"act": a.act, "hits": hits,
                       "n_sentinel": int(len(addrs)), "bad": int(bad)})

        # 等 CD 走完再下一轮，否则哨兵还没回来
        if rep + 1 < a.reps:
            waitfor = 14.0
            print("[cd] 等 %.1fs 让 CD 走完 …" % waitfor)
            time.sleep(waitfor)

    act.close()

    # ------------------------------------------------------ 汇总
    if not rounds:
        raise SystemExit("[cd] 没有有效轮次")
    sets = [set(h[0] for h in r["hits"]) for r in rounds]
    if len(sets) > 1:
        common = set.intersection(*sets)
        print("\n[cd] 跨轮共同候选 %d 个（必须出现 >=2 次才可信）" % len(common))
    else:
        common = sets[0]
        print("\n[cd] 只有 1 轮，候选 %d 个（需 --reps 2 复核）" % len(common))

    final = []
    for addr in sorted(common):
        vals = []
        for r in rounds:
            for h in r["hits"]:
                if h[0] == addr:
                    vals.append((h[1], h[2]))
        final.append({"addr": "0x%x" % addr, "pairs": vals})
    for f in final[: a.max_print]:
        print("   ★ %s  %s" % (f["addr"], f["pairs"]))

    with open(a.json, "w", encoding="utf-8") as fp:
        json.dump({"pid": int(rd.pid()) if rd.pid() else None,
                   "act": a.act, "window": ["0x%x" % lo, "0x%x" % hi],
                   "ts": time.time(), "rounds": rounds,
                   "common": final}, fp, ensure_ascii=False, indent=1)
    print("\n[cd] 落盘 %s" % a.json)
    if not final:
        print("[cd] 结论：本窗口本轮没有找到 CD 字段。"
              "下一步：加大 --span，或换 --around 到 opp 基址，或先确认无尽火力已关。")


if __name__ == "__main__":
    main()
