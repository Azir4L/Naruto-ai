# -*- coding: utf-8 -*-
"""结构指纹全量扫：不依赖 klass，直接找「Q32.32 坐标三元组 + flag==1」对象。

★ 为什么这么做：`nrtclass --class KHTransform` 只回 111 个实例，结构合格
  的只有 2 个（同坐标 = 我方）。对手的 transform 要么属于另一个类，要么
  落在 nrtclass 的 `is_heap_seg`（>=1MB）过滤之外。既然坐标的**字节布局**
  是稳定的（+0x80/+0x90/+0xA0 各 8 字节 Q32.32 值，紧跟 8 字节 flag==1，
  且 y 分量恒 0），就直接按布局扫。

★ 2026-11-11 前置修复：`mem_dd.read` 之前用 `adb shell` 读二进制，PTY 会把
  0x0a 变成 0x0d 0x0a，整段错位 —— 已改 `adb exec-out`。本轮所有扫描都
  建立在这个修复之上。

判据（可调）：
  v[off]       = int64 / 2^32 = x      |x| < 14 且 |x| > 0.01
  v[off+0x10]  = y                     |y| < 0.05
  v[off+0x20]  = z                     |z| < 14 且 |z| > 0.01
  v[off+0x08] == 1, v[off+0x18] == 1, v[off+0x28] == 1
  off % 8 == 0

用法: py -u _scan_struct.py [--min-kb 4] [--max-mb 2048] [--gap 0.02]
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

import mem_dd as MD

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "ckpt", "_struct_scan.json")
Q = 4294967296.0
ARENA = 14.0
ONE = 1


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


def maps_rows(pid):
    r = subprocess.run([ADB, "shell", "cat /proc/%d/maps" % pid],
                       capture_output=True, timeout=60)
    txt = (r.stdout or b"").decode("utf-8", "replace")
    rows = []
    for L in txt.splitlines():
        L = L.rstrip()
        if "-" not in L:
            continue
        try:
            rng, rest = L.split(None, 1)
            lo_s, hi_s = rng.split("-")
            lo, hi = int(lo_s, 16), int(hi_s, 16)
        except Exception:
            continue
        parts = rest.split()
        if len(parts) < 2:
            continue
        rows.append({"lo": lo, "hi": hi, "perm": parts[0],
                     "name": " ".join(parts[5:]) if len(parts) > 5 else ""})
    return rows


def hits_in(buf, lo):
    """在 buf（起始地址 lo）里找结构指纹，返回 [(addr, x, y, z)]。"""
    n = len(buf) // 8
    if n < 8:
        return []
    v = np.frombuffer(buf[:n * 8], dtype="<i8")
    u = np.frombuffer(buf[:n * 8], dtype="<u8")
    # 需要 off+0x28+8 <= n*8  →  最大 off 索引 = n - 7
    m = n - 7
    if m <= 0:
        return []
    idx = np.arange(m)
    x = v[idx] / Q
    fx = u[idx + 1]
    y = v[idx + 2] / Q
    fy = u[idx + 3]
    z = v[idx + 4] / Q
    fz = u[idx + 5]
    sel = ((np.abs(x) < ARENA) & (np.abs(x) > 0.01)
           & (np.abs(y) < 0.05)
           & (np.abs(z) < ARENA) & (np.abs(z) > 0.01)
           & (fx == ONE) & (fy == ONE) & (fz == ONE))
    out = []
    for i in np.nonzero(sel)[0]:
        o = int(i) * 8
        out.append((lo + o, float(x[i]), float(y[i]), float(z[i])))
    return out


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    min_kb, max_mb, gap = 4, 2048, 0.02
    a = sys.argv
    for i, s in enumerate(a):
        if s == "--min-kb":
            min_kb = int(a[i + 1])
        if s == "--max-mb":
            max_mb = int(a[i + 1])
        if s == "--gap":
            gap = float(a[i + 1])
    print("[st] pid=%d  段 %dKB~%dMB" % (pid, min_kb, max_mb), flush=True)

    rows = maps_rows(pid)
    todo = [r for r in rows
            if "w" in r["perm"] and not r["name"].startswith("[")
            and min_kb * 1024 <= r["hi"] - r["lo"] <= max_mb * 1048576]
    tot = sum(r["hi"] - r["lo"] for r in todo) / 1048576.0
    print("[st] 待扫 %d 段 / %.1f MB" % (len(todo), tot), flush=True)

    t0 = time.time()
    all_hits = []
    for i, r in enumerate(todo):
        lo, hi = r["lo"], r["hi"]
        b = MD.read(pid, lo, hi - lo, gap=gap)
        if b:
            hs = hits_in(b, lo)
            all_hits += hs
            if hs:
                print("[st] %#x-%.1fMB → %d 命中" % (lo, (hi - lo) / 1048576.0, len(hs)),
                      flush=True)
        if (i + 1) % 150 == 0:
            print("[st] %d/%d  %.0fs  hits=%d  alive=%s"
                  % (i + 1, len(todo), time.time() - t0, len(all_hits),
                     real_pid() == pid), flush=True)
        if real_pid() != pid:
            print("[st] 进程死了，停", flush=True)
            break
    print("[st] 完成 %.0fs  hits=%d" % (time.time() - t0, len(all_hits)), flush=True)

    # 按坐标聚类（同坐标可能是同一个对象的多份拷贝）
    groups = {}
    for addr, x, y, z in all_hits:
        key = (round(x, 3), round(z, 3))
        groups.setdefault(key, []).append(addr)
    print("[st] 不同坐标 %d 个" % len(groups), flush=True)
    for (x, z), addrs in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:25]:
        print("   (%7.3f, %7.3f) × %d  e.g. %#x" % (x, z, len(addrs), addrs[0]),
              flush=True)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "t": time.time(),
                   "hits": [[a_, x, y, z] for a_, x, y, z in all_hits],
                   "groups": [{"x": k[0], "z": k[1], "n": len(v),
                               "addrs": ["%#x" % a_ for a_ in v]}
                              for k, v in groups.items()]}, f,
                  ensure_ascii=False, indent=1)
    print("[st] → %s" % OUT, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
