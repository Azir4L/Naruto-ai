#!/usr/bin/env python
"""技能 CD 定位 v3 —— 流式扫描，不把内存读进 Python（避免挤崩 libhoudini）。

## 为什么改成流式
之前的实现用 `read_block` 把整段读成 Python bytes：
    arena 段 40 MB、200 MB 窗口都试过，一次只读不写也会让游戏 SIGSEGV。
崩溃栈全在 `libhoudini.so` / `libzyte.so`（ARM→x86 转译层）——
大块 process_vm_readv 会强制换入大量匿名页，把 houdini 的翻译缓存挤爆。
`nrtcd` 的 `--vh` 模式逐页（4 KB）读、读完立刻丢，所以它不崩。
本脚本照抄这个思路：**逐 4 KB 页流式比对，只保留命中的地址**。

## 判定
CD 的形态（实测确认）：
    就绪 = 100.0
    按下 = 满 CD 秒数，之后每秒 -1
    → 两级值域交集：t0 ∈ [cd*0.97, cd*1.03]，t+1s ∈ [cd-1.35, cd-0.65]

用法：
    py cd_find.py                  # 扫全部动作
    py cd_find.py --act 10 --cd 12
    py cd_find.py --verify         # 复核 models/cd_field.json 里的地址
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

CACHE = os.path.join(HERE, "..", "models", "cd_field.json")
PAGE = 4096
READY = 100.0

JOBS = [
    (10, "skill1", 12.0),
    (11, "skill2", 10.0),
    (12, "skill3", 12.0),
    (16, "scroll", 15.0),
    (15, "summon", 20.0),
    (13, "sub", 5.0),
]


def _reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def rw_ranges(pid, max_mb=400.0):
    """返回 [(lo, hi)] 可写、且不是设备/图形/音频缓冲的段。"""
    cp = R.su("cat /proc/%d/maps" % pid)
    t = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(t, bytes):
        t = t.decode(errors="replace")
    skip = ("/dev/", "dalvik", "gralloc", "EGL", "jit", "media", "vdso", "vvar",
            "(deleted)", "ashmem", "memfd")
    out = []
    for line in t.splitlines():
        p = line.split()
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if (hi - lo) / 1048576 > max_mb:
            continue
        nm = p[-1] if len(p) > 5 else ""
        if any(s in nm for s in skip):
            continue
        out.append((lo, hi))
    return out


def page_read(rd, lo, hi, step=PAGE, maxpg=None):
    """流式逐页读，返回 (offsets_in_lo, array_of_floats_per_page) 的生成器。"""
    n = (hi - lo) // step
    if maxpg:
        n = min(n, maxpg)
    for i in range(n):
        a = lo + i * step
        try:
            raw, _ = rd.read_block(a, step)
        except Exception:
            continue
        m = len(raw) // 4 * 4
        if m < 16:
            continue
        yield a, np.frombuffer(raw[:m], dtype="<f4")


def hunt(pid, act, cd, gap_s=1.0, span=0.03):
    """两级值域交集（流式）。返回 [(addr, v)]。"""
    rd, _ = _reader()
    ranges = rw_ranges(pid)
    lo1, hi1 = cd * (1 - span), cd * (1 + span)
    lo2, hi2 = cd - 1.35, cd - 0.65

    act_c = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(2.0)

    act_c.send("act1 %d" % act)
    time.sleep(0.16)
    act_c.send("act1 8")

    hits = []
    t0 = time.time()
    for lo, hi in ranges:
        for a, arr in page_read(rd, lo, hi):
            ok = (arr > lo1) & (arr < hi1)
            if not ok.any():
                continue
            idx = np.where(ok)[0]
            for i in idx:
                hits.append(a + int(i) * 4)
    t1 = time.time()

    act_c.send("act1 8")
    time.sleep(max(0.0, gap_s - (t1 - t0)))
    t_after = time.time() - t0

    # 第二批：回读命中地址
    keep = []
    for i in range(0, len(hits), 200):
        part = hits[i:i + 200]
        try:
            vals = rd.read_f32(part)
        except Exception:
            continue
        for a, v in zip(part, vals):
            if lo2 < v < hi2:
                keep.append((a, v))
    print("  扫 %d 段 / %.0fs  第一批 %d 个 → 第二批 %d 个（+%.1fs）"
          % (len(ranges), t1 - t0, len(hits), len(keep), t_after - (t1 - t0)))
    return keep


def verify(addr, act, cd, secs=None):
    rd, _ = _reader()
    secs = secs or min(cd + 1.5, 14.0)
    c = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(2.0)
    raw, _ = rd.read_block(addr, 4)
    print("  复位后 raw=%.3f" % struct.unpack("<f", raw[:4])[0])
    c.send("act1 %d" % act)
    time.sleep(0.16)
    c.send("act1 8")
    seq = []
    t0 = time.time()
    while time.time() - t0 < secs:
        raw, _ = rd.read_block(addr, 4)
        seq.append(struct.unpack("<f", raw[:4])[0])
        time.sleep(0.7)
    print("  序列 %s" % ["%.1f" % v for v in seq])
    mid = [v for v in seq if 0.3 < v < cd + 1.0]
    ok = len(mid) >= 2 and (max(mid) - min(mid)) >= 1.5 and max(seq) >= 50
    print("  -> %s" % ("PASS" if ok else "FAIL"))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=0)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--gap", type=float, default=1.0)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--addr", default="")
    args = ap.parse_args()

    pid = S._pid_int()
    print("pid %d" % pid)

    if args.verify:
        with open(CACHE, "r", encoding="utf-8") as f:
            payload = json.load(f)
        m = payload.get("map", {})
        for name, rec in list(m.items()):
            a = int(rec["addr"], 16)
            act = rec.get("act")
            cd = rec.get("cd", 12.0)
            if not act:
                act = {n: i for i, n, _ in JOBS}.get(name)
            print("\n=== %s %s CD=%.0f ===" % (name, rec["addr"], cd))
            ok = verify(a, act, cd)
            rec["verified"] = ok
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        return

    jobs = [(args.act, "act%d" % args.act, args.cd)] if args.act else JOBS
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except Exception:
        payload = {}
    payload.setdefault("map", {})
    payload["pid"] = pid

    for act, name, cd in jobs:
        print("\n=== %s (act1 %d) CD=%.0fs ===" % (name, act, cd))
        res = hunt(pid, act, cd, args.gap)
        res.sort(key=lambda x: -x[1])
        for a, v in res[:10]:
            print("    %#x  v=%.3f" % (a, v))
        if not res:
            print("  !! 无候选")
            continue
        # 逐个复核（最多 3 个）
        best = None
        for a, _v in res[:3]:
            print("  --- 复核 %#x ---" % a)
            if verify(a, act, cd):
                best = a
                break
            time.sleep(1.0)
        if best:
            payload["map"][name] = {"addr": "0x%x" % best, "cd": cd, "act": act,
                                    "verified": True}
            print("  -> 选定 %#x" % best)
        else:
            payload["map"][name] = {"addr": "0x%x" % res[0][0], "cd": cd,
                                    "act": act, "verified": False}
            print("  -> 只留弱候选 %#x" % res[0][0])

    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print("\n=== 汇总 ===")
    for k, v in payload["map"].items():
        print("  %-7s %-14s CD %-4s %s" % (k, v["addr"], v.get("cd"),
                                           "OK" if v.get("verified") else "weak"))
    print("-> %s" % CACHE)


if __name__ == "__main__":
    main()
