#!/usr/bin/env python
"""全 rw 段双向回摆扫描 + 落盘候选（供后续批量验证）。

判据（与 pos_scan_segs 相同，但这里把所有候选都存下来，不只打印）：
    |vE-vH| > TH, |vW-vH| > TH, sign 相反, 幅度比 ∈ [0.2, 5], |vH| < 20000

float32 与 float64 都扫。每段 3 趟读（H / E / W），段之间复位一次保证起点一致。

输出 models/pos_cand.json：
    {"pid":..., "segs":[[lo,size,name],...],
     "cand":[{"seg":lo,"off":N,"w":4|8,"vH":..,"vE":..,"vW":..}]}

用法：py pos_scan_all.py [--min-mb 16] [--th 1.0]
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
from nrtnet import ActClient

CHUNK_MB = 32
OUT = os.path.join(HERE, "..", "models", "pos_cand.json")


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先跑 py arena.py）")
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


def read_raw(rd, lo, ln):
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
        if not raw:
            buf.extend(b"\x00" * n)
        else:
            buf.extend(raw)
            if len(raw) < n:
                buf.extend(b"\x00" * (n - len(raw)))
    return np.frombuffer(bytes(buf), dtype=np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mb", type=float, default=16.0)
    ap.add_argument("--th", type=float, default=1.0)
    ap.add_argument("--steps", type=float, default=0.85)
    args = ap.parse_args()

    rd, pid = reader()
    segs = [s for s in rw_segs(pid) if s[1] / 1048576 >= args.min_mb]
    print("pid %d  %d 段（≥%.0f MB）/ %.1f MB\n" %
          (pid, len(segs), args.min_mb, sum(s[1] for s in segs) / 1048576))

    act = ActClient()
    cand = []
    t_all = time.time()

    for k, (lo, ln, nm) in enumerate(segs):
        t = time.time()
        R.tap(1024, 88)
        time.sleep(1.35)
        B0 = read_raw(rd, lo, ln)
        act.send("act1 2")
        time.sleep(args.steps)
        act.send("act1 8")
        time.sleep(0.35)
        B1 = read_raw(rd, lo, ln)
        R.tap(1024, 88)
        time.sleep(1.35)
        act.send("act1 6")
        time.sleep(args.steps)
        act.send("act1 8")
        time.sleep(0.35)
        B2 = read_raw(rd, lo, ln)

        n = min(len(B0), len(B1), len(B2))
        for w, dt in ((4, "<f4"), (8, "<f8")):
            m = n // w * w
            a0 = np.frombuffer(B0[:m], dtype=dt).astype(np.float64)
            a1 = np.frombuffer(B1[:m], dtype=dt).astype(np.float64)
            a2 = np.frombuffer(B2[:m], dtype=dt).astype(np.float64)
            ok = np.isfinite(a0) & np.isfinite(a1) & np.isfinite(a2)
            dE = np.where(ok, a1 - a0, 0.0)
            dW = np.where(ok, a2 - a0, 0.0)
            sel = (ok & (np.abs(a0) < 20000)
                   & (np.abs(dE) > args.th) & (np.abs(dW) > args.th)
                   & (np.sign(dE) != np.sign(dW))
                   & (np.abs(dE) / np.maximum(np.abs(dW), 1e-12) > 0.2)
                   & (np.abs(dE) / np.maximum(np.abs(dW), 1e-12) < 5.0))
            idx = np.where(sel)[0]
            for i in idx:
                cand.append({"seg": lo, "off": int(i) * w, "w": w,
                             "vH": float(a0[i]), "vE": float(a1[i]), "vW": float(a2[i])})
        print("[%2d/%d] %#012x %7.1f MB %-16s  候选累计 %6d   %.1fs"
              % (k + 1, len(segs), lo, ln / 1048576, nm[:16], len(cand), time.time() - t))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "segs": segs, "th": args.th, "cand": cand}, f,
                  ensure_ascii=False)
    print("\n总计候选 %d 个，用时 %.0fs -> %s" % (len(cand), time.time() - t_all, OUT))

    # 按 |dE|+|dW| 排序给前 30 个预览
    cand.sort(key=lambda c: -abs(c["vE"] - c["vH"]) - abs(c["vW"] - c["vH"]))
    print("\n幅度最大的 30 个：")
    for c in cand[:30]:
        print("  %#012x+%#08x  w=%d  H=%12.4f  E=%+10.3f  W=%+10.3f"
              % (c["seg"], c["off"], c["w"], c["vH"],
                 c["vE"] - c["vH"], c["vW"] - c["vH"]))


if __name__ == "__main__":
    main()
