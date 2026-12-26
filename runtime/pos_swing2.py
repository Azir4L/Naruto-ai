#!/usr/bin/env python
"""双向回摆扫描 v2 —— 小量程版（关键假设：坐标是「身位」单位的 0..10 小浮点）。

上一版 pos_scan_all.py 的阈值是 th=1.0 绝对值、|v|<20000，**恰好把 0..10 身位坐标漏掉**
（走一步只变 0.2~0.5 身位，过不了 >1.0 的门）。本版：

  判据：|vHome| <= MAXV(默认 12)           ← 排除时钟/位型垃圾
        |vE - vH| > TH(默认 0.03)
        |vW - vH| > TH
        sign(vE-vH) != sign(vW-vH)          ← 反向回摆
        0.3 <= |dE|/|dW| <= 3
  然后把候选做**第二轮**同一套动作复测，两轮都在的才算真。

用 4 字节与 8 字节 float 都扫（对齐 4）。

用法：
  py pos_swing2.py --seg arena          # 只扫 fighter 所在段（1.7 MB，秒级）
  py pos_swing2.py --seg all --min-mb 1 # 全 rw 段（较慢）
  py pos_swing2.py --seg all --min-mb 8 --rounds 2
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
OUT = os.path.join(HERE, "..", "models", "pos_swing2.json")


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


def arena_seg(pid):
    """fighter 所在段（用血量字段定位）。"""
    rec = S.load()
    a = rec.get("self_cur") or rec.get("self")
    if isinstance(a, str):
        a = int(a, 16)
    a = int(a)
    for lo, ln, nm in rw_segs(pid):
        if lo <= a < lo + ln:
            return [(lo, ln, nm)]
    raise SystemExit("找不到 fighter 所在段")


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
        buf.extend(raw if raw else b"\x00" * n)
        if not raw or len(raw) < n:
            buf.extend(b"\x00" * (n - (len(raw) if raw else 0)))
    return np.frombuffer(bytes(buf), dtype=np.uint8)


def snap(rd, lo, ln):
    return read_raw(rd, lo, ln)


def move(act, idx, steps):
    act.send("act1 %d" % idx)
    time.sleep(steps)
    act.send("act1 8")
    time.sleep(0.30)


def one_round(rd, act, lo, ln, steps):
    R.tap(1024, 88)
    time.sleep(1.35)
    H = snap(rd, lo, ln)
    move(act, 2, steps)          # E
    E = snap(rd, lo, ln)
    R.tap(1024, 88)
    time.sleep(1.35)
    move(act, 6, steps)          # W
    W = snap(rd, lo, ln)
    return H, E, W


def judge(H, E, W, th, maxv):
    n = min(len(H), len(E), len(W))
    out = {}
    for w, dt in ((4, "<f4"), (8, "<f8")):
        m = n // w * w
        h = np.frombuffer(H[:m], dtype=dt).astype(np.float64)
        e = np.frombuffer(E[:m], dtype=dt).astype(np.float64)
        ww = np.frombuffer(W[:m], dtype=dt).astype(np.float64)
        ok = np.isfinite(h) & np.isfinite(e) & np.isfinite(ww) & (np.abs(h) <= maxv)
        dE = np.where(ok, e - h, 0.0)
        dW = np.where(ok, ww - h, 0.0)
        r = np.abs(dE) / np.maximum(np.abs(dW), 1e-12)
        sel = (ok & (np.abs(dE) > th) & (np.abs(dW) > th)
               & (np.sign(dE) != np.sign(dW)) & (r > 0.3) & (r < 3.0))
        idx = np.where(sel)[0]
        out[w] = (idx, h, dE, dW)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", default="arena", choices=["arena", "all"])
    ap.add_argument("--min-mb", type=float, default=1.0)
    ap.add_argument("--steps", type=float, default=0.55)
    ap.add_argument("--th", type=float, default=0.03)
    ap.add_argument("--maxv", type=float, default=12.0)
    ap.add_argument("--rounds", type=int, default=2)
    args = ap.parse_args()

    rd, pid = reader()
    segs = arena_seg(pid) if args.seg == "arena" else \
        [s for s in rw_segs(pid) if s[1] / 1048576 >= args.min_mb]
    print("pid %d  %d 段 / %.1f MB  th=%.3f maxv=%.1f"
          % (pid, len(segs), sum(s[1] for s in segs) / 1048576, args.th, args.maxv))

    act = ActClient()
    survivors = None        # set of (seg_lo, off, w)
    report = {}
    t0 = time.time()

    for rd_i in range(args.rounds):
        print("\n===== 第 %d 轮 =====" % (rd_i + 1))
        found = set()
        info = {}
        for k, (lo, ln, nm) in enumerate(segs):
            H, E, W = one_round(rd, act, lo, ln, args.steps)
            res = judge(H, E, W, args.th, args.maxv)
            cnt = 0
            for w, (idx, h, dE, dW) in res.items():
                for i in idx:
                    key = (lo, int(i) * w, w)
                    found.add(key)
                    info[key] = (float(h[i]), float(dE[i]), float(dW[i]))
                    cnt += 1
            print("  [%2d/%d] %#012x %7.1f MB %-14s  本轮 %4d  累计 %5d  %.1fs"
                  % (k + 1, len(segs), lo, ln / 1048576, nm[:14], cnt,
                     len(found), time.time() - t0))
            if args.seg == "arena" and len(found) > 4000:
                print("  （候选过多，阈值放宽无效，先看前 40 个）")
                break

        if survivors is None:
            survivors = found
        else:
            survivors = survivors & found
            print("  —— 两轮交集：%d" % len(survivors))

        # 打印本轮最像的
        scored = sorted(found, key=lambda k: -abs(info[k][1]))
        print("\n  本轮幅度最大的 20 个：")
        for key in scored[:20]:
            lo, off, w = key
            h, dE, dW = info[key]
            print("    %#012x+%#08x w=%d  H=%9.4f  dE=%+8.4f  dW=%+8.4f  |dE|=%7.4f"
                  % (lo, off, w, h, dE, dW, abs(dE)))

    print("\n===== 最终 =====")
    surv = sorted(survivors or [])
    print("幸存者 %d 个" % len(surv))
    for key in surv[:60]:
        lo, off, w = key
        h, dE, dW = info.get(key, (0, 0, 0))
        print("  %#012x+%#08x w=%d  H=%9.4f  dE=%+8.4f  dW=%+8.4f" % (lo, off, w, h, dE, dW))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "th": args.th, "maxv": args.maxv,
                   "surv": [{"seg": a, "off": b, "w": c,
                             "H": info.get((a, b, c), (0, 0, 0))[0]}
                            for a, b, c in surv]}, f, ensure_ascii=False, indent=1)
    print("\n-> %s   (%.0fs)" % (OUT, time.time() - t0))


if __name__ == "__main__":
    main()
