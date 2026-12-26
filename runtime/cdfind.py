#!/usr/bin/env python
"""从内存里找技能 / 秘卷 / 通灵的冷却计时器。

原理：按下一个技能后，游戏会创建一个「剩余秒数」的 float，从满 CD 开始
**单调递减到 0**。所以在 arena 段里连续采样 N 次，找满足下列条件的 float32 槽：

    v0 > v1 > v2 > ... > vN-1        （严格单调递减）
    v0 ∈ [0.5, 30]                    （满 CD 不会超过 30 秒）
    相邻两次的差值 ≈ 采样间隔（±60%）  （是「秒」，不是别的量）

命中后再做一次「不按技能」的对照：真 CD 在静置时不出现递减（已经归零）。

用法：
    py cdfind.py --act 10 --cd 12      # 一技能（12s）
    py cdfind.py --act 11 --cd 10      # 二技能（10s）
    py cdfind.py --act 16 --cd 15      # 秘卷
    py cdfind.py --act 15 --cd 20      # 通灵
    py cdfind.py --act 10 --watch 0x...,0x...   # 复核已找到的地址
"""
import os
import sys
import time
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import pos_mem
from nrtnet import ActClient

CHUNK_MB = 32
OUT = os.path.join(HERE, "..", "models", "cd_field.json")


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def rw_segs(pid):
    cp = R.su("cat /proc/%d/maps" % pid)
    txt = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(txt, bytes):
        txt = txt.decode(errors="replace")
    rows = []
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        rows.append((lo, hi - lo, p[-1] if len(p) > 5 else "[anon]"))
    rows.sort(key=lambda r: -r[1])
    return rows


def arena_seg(pid):
    rec = S.load()
    a = rec.get("self_cur") or rec.get("self")
    a = int(a, 16) if isinstance(a, str) else int(a)
    for lo, ln, nm in rw_segs(pid):
        if lo <= a < lo + ln:
            return lo, ln
    raise SystemExit("找不到 fighter 段")


def read_seg(rd, lo, ln):
    buf = bytearray()
    CH = CHUNK_MB * 1024 * 1024
    for off in range(0, ln, CH):
        n = min(CH, ln - off)
        try:
            res = rd.read_block(lo + off, n, chunk=256 * 1024)
        except Exception:
            buf.extend(b"\x00" * n)
            continue
        raw = res[0] if isinstance(res, tuple) else res
        buf.extend(raw if raw else b"\x00" * n)
        if not raw or len(raw) < n:
            buf.extend(b"\x00" * (n - (len(raw) if raw else 0)))
    return np.frombuffer(bytes(buf), dtype=np.uint8)


def floats(raw):
    m = len(raw) // 4 * 4
    return np.frombuffer(raw[:m], dtype="<f4").astype(np.float32)


def find(snaps, dt, cd):
    """snaps: list of float32 arrays（同一地址序列）。返回候选偏移列表。"""
    n = min(len(a) for a in snaps)
    stack = np.stack([a[:n] for a in snaps])
    ok = np.ones(n, dtype=bool)
    ok &= np.isfinite(stack).all(axis=0)
    ok &= (stack[0] > 0.4) & (stack[0] < 31.0)     # 满 CD 范围
    # 严格单调递减
    for k in range(len(snaps) - 1):
        ok &= (stack[k] > stack[k + 1] - 1e-6)
    # 差值 ≈ dt（±70%）
    d = stack[0] - stack[-1]
    ok &= (d > dt * (len(snaps) - 1) * 0.25)
    ok &= (d < dt * (len(snaps) - 1) * 2.5)
    return np.where(ok)[0], stack


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--dt", type=float, default=1.2)
    ap.add_argument("--watch", default="")
    args = ap.parse_args()

    rd, pid = reader()
    act = ActClient()

    if args.watch:
        addrs = [int(x, 16) for x in args.watch.split(",")]
        print("监控 %d 个地址（每 0.3 s，共 8 次）：" % len(addrs))
        prev = None
        for k in range(8):
            vals = []
            for a in addrs:
                raw, _ = rd.read_block(a, 4)
                vals.append(np.frombuffer(raw[:4], dtype="<f4")[0])
            print("  t=%.1fs  %s" % (k * 0.3, ["%.4f" % v for v in vals]))
            prev = vals
            time.sleep(0.3)
        return

    lo, ln = arena_seg(pid)
    print("pid %d  段 %#x  %.1f MB   action=%d  cd=%.1f" % (pid, lo, ln / 1048576, args.act, args.cd))

    # 先确认技能可用（复位 + 拉敌人到身边）
    R.tap(1024, 88)
    time.sleep(1.5)
    import panel as P
    P.summon_enemy()
    time.sleep(1.4)

    snap = []
    t0 = time.time()
    act.send("act1 %d" % args.act)
    snap.append(floats(read_seg(rd, lo, ln)))       # 刚按下
    for k in range(args.n - 1):
        time.sleep(args.dt)
        snap.append(floats(read_seg(rd, lo, ln)))
    act.send("act1 8")
    print("采样 %d 次，用时 %.1fs" % (len(snap), time.time() - t0))

    idx, stack = find(snap, args.dt, args.cd)
    print("\n单调递减且量级像 CD 的槽：%d 个" % len(idx))
    for i in idx[:40]:
        print("  %#012x+%#08x  %s" % (lo, int(i) * 4,
                                      ["%.2f" % stack[k][i] for k in range(len(snap))]))

    if len(idx):
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "act": args.act, "cd": args.cd,
                       "segs": lo, "cand": ["0x%x" % (lo + int(i) * 4) for i in idx[:400]]},
                      f, ensure_ascii=False, indent=1)
        print("\n-> %s" % OUT)

    # 静置对照：不按技能，同样采样，看这批地址是否还递减
    if len(idx):
        print("\n=== 静置对照（不按技能）===")
        time.sleep(args.cd + 1.0)
        snap2 = [floats(read_seg(rd, lo, ln))]
        for k in range(args.n - 1):
            time.sleep(args.dt)
            snap2.append(floats(read_seg(rd, lo, ln)))
        still = []
        for i in idx:
            v = [s[i] for s in snap2]
            if all(abs(x) < 1e-6 for x in v):
                still.append(i)
        print("静置时恒为 0 的：%d / %d" % (len(still), len(idx)))
        for i in still[:20]:
            print("  %#012x+%#08x  " % (lo, int(i) * 4)
                  + " ".join("%.3f" % stack[k][i] for k in range(len(snap))))


if __name__ == "__main__":
    main()
