#!/usr/bin/env python
"""轻量定位技能 CD：只在 arena 段内做「值域两段交集」。

为什么不复用 nrtcd：它对全部 rw 段（1.5 GB）做页级 hash，峰值内存太大，
实测会把游戏挤崩（pid 21083 → 8949 → 11614）。这里把范围压到 fighter 所在的
arena 段（1.7~32 MB），单趟读 0.03~1.0 s，对游戏几乎无影响。

判定逻辑（CD 的真实形态，2026-11-03 实测）：
    就绪 = 100.0
    按下 = 满 CD 秒数（12.0 / 10.0 ...），之后每秒 -1
    所以：按下瞬间落在 [8, 25]，2 秒后落在 [6, 23]，且 v1 - v2 ≈ 2.0

用法：
    py cdlight.py --act 10 --cd 12
    py cdlight.py --act 10 --cd 12 --seg all --max-mb 32   # 换更大范围
"""
import os
import sys
import time
import json
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

OUT = os.path.join(HERE, "..", "models", "cd_field.json")
SENTINEL = np.float32(100.0)

ACTS = {
    9: ("attack", 0.25),
    10: ("skill1", 12.0),
    11: ("skill2", 10.0),
    12: ("skill3", 12.0),
    16: ("scroll", 15.0),
    15: ("summon", 20.0),
}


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
            return [(lo, ln, nm)]
    raise SystemExit("找不到 fighter 段")


def read_seg_floats(rd, lo, ln):
    raw, _bad = rd.read_block(lo, ln, chunk=256 * 1024)
    m = len(raw) // 4 * 4
    return np.frombuffer(raw[:m], dtype="<f4")


def find(segs, rd, act, idx, cd, dt=2.0, verbose=True):
    """在 segs 里找「按下瞬间 [cd*0.55, cd*1.15]，dt 后 [cd*0.55-dt-2, cd*1.15-dt+2]」的槽。"""
    lo1, hi1 = cd * 0.55, cd * 1.15
    lo2, hi2 = max(0.0, lo1 - dt - 2.0), hi1 - dt + 2.0
    if verbose:
        print("值域：[%.2f, %.2f] → %.1fs 后 [%.2f, %.2f]" % (lo1, hi1, dt, lo2, hi2))

    # snapshot：先把每个段整段读进来，按下前也读一次用于识别哨兵
    pre = {}
    for lo, ln, nm in segs:
        pre[lo] = read_seg_floats(rd, lo, ln)

    act.send("act1 %d" % idx)
    snaps = []
    t0 = time.time()
    for k in range(3):
        if k:
            time.sleep(dt if k == 1 else 0.05)
        d = {}
        for lo, ln, nm in segs:
            d[lo] = read_seg_floats(rd, lo, ln)
        snaps.append(d)
    act.send("act1 8")
    if verbose:
        print("采样 3 次，用时 %.1fs" % (time.time() - t0))

    out = []
    for lo, ln, nm in segs:
        a0, a1, a2 = pre[lo], snaps[0][lo], snaps[1][lo]
        n = min(len(a0), len(a1), len(a2))
        ok = (np.isfinite(a1[:n]) & np.isfinite(a2[:n]))
        ok &= (a1[:n] > lo1) & (a1[:n] < hi1)
        ok &= (a2[:n] > lo2) & (a2[:n] < hi2)
        r = a1[:n] - a2[:n]
        ok &= (r > dt * 0.5) & (r < dt * 1.8)
        idxs = np.where(ok)[0]
        for i in idxs:
            out.append((lo + int(i) * 4, float(a0[i]), float(a1[i]), float(a2[i]), nm))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=None)
    ap.add_argument("--seg", default="arena", choices=["arena", "all"])
    ap.add_argument("--max-mb", type=float, default=40.0)
    ap.add_argument("--dt", type=float, default=2.0)
    args = ap.parse_args()

    name, cd_def = ACTS.get(args.act, ("act%d" % args.act, 12.0))
    cd = args.cd if args.cd is not None else cd_def
    rd, pid = reader()
    segs = arena_seg(pid) if args.seg == "arena" else \
        [s for s in rw_segs(pid) if s[1] / 1048576 <= args.max_mb]
    print("pid %d  %d 段 / %.1f MB  动作 %s(%d)  CD %.1fs"
          % (pid, len(segs), sum(s[1] for s in segs) / 1048576, name, args.act, cd))

    act = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(1.8)
    P.summon_enemy()
    time.sleep(1.4)

    res = find(segs, rd, act, args.act, cd, dt=args.dt)
    print("\n候选 %d 个：" % len(res))
    res.sort(key=lambda x: -x[2])
    for a, v0, v1, v2, nm in res[:30]:
        print("  %#x  pre=%7.3f  t0=%7.3f  t+%.1f=%7.3f  %s" % (a, v0, v1, args.dt, v2, nm))

    if res:
        best = res[0]
        payload = {}
        try:
            with open(OUT, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            payload = {}
        payload.setdefault("map", {})[name] = {"addr": "0x%x" % best[0], "cd": cd,
                                               "v0": best[2], "pid": pid}
        payload["pid"] = pid
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
