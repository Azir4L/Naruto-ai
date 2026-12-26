# -*- coding: utf-8 -*-
"""在 4 MB 的「角色状态段」里做三段差分，定位对手 float32 坐标槽。

★ 依据（2026-11-11 实测）：
  - 我方世界坐标 (-7.7362, -0.7598) 的 float32 命中，**除 metadata 段外**
    有 101 个全部落在 `0x765260000000-0x765260402000`（4.0 MB 匿名 rw 段）。
  - 该段里的三元组形如 `(x, h, v)` 且 `h == v`（对应世界 y=0），
    与 `pos_live._conv` 的 `(x, 离地高度, 竖直)` 约定一致。
  → 角色（我方 + 对手）的状态就在这 4 MB 里，直接三段差分即可。

三段差分：
  A  → 拖走我方 → B     （A→B 变化 = 我方一族）
  B  → 改变敌人位置 → C  （B→C 变化 = 对手一族）

用法: py -u _diag_4mb.py
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

import mem_dd as MD
import transform as T

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "ckpt", "_diag_4mb.json")
Q = 4294967296.0
SEG_LO = 0x765260000000
SEG_LEN = 4 << 20


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


def floats(pid, lo, ln):
    b = MD.read(pid, lo, ln, gap=0.03)
    if not b:
        return None
    n = len(b) // 4
    if n < 8:
        return None
    return np.frombuffer(b[:n * 4], dtype="<f4").astype(np.float64)


def cand_idx(v):
    """(x, h, v) 三元组候选下标：|x|<=14, h==v 或 |h|<3.6 且 |v|<3.6, 非全零。"""
    n = len(v)
    if n < 4:
        return np.array([], dtype=int)
    x = v[0:n - 2]
    h = v[1:n - 1]
    w = v[2:n]
    sel = ((np.abs(x) <= 14.0) & (np.abs(x) > 0.02)
           & (np.abs(h) <= 3.6) & (np.abs(w) <= 3.6)
           & np.isfinite(x) & np.isfinite(h) & np.isfinite(w))
    return np.nonzero(sel)[0]


def tap(x, y, w=1.0):
    subprocess.run([ADB, "shell", "input", "tap", str(x), str(y)],
                   capture_output=True, timeout=40)
    time.sleep(w)


def drag(dx, dy, ms=2000):
    sx, sy = T.STICK
    subprocess.run([ADB, "shell", "input", "swipe",
                    str(sx), str(sy), str(sx + dx), str(sy + dy), str(ms)],
                   capture_output=True, timeout=max(9.0, ms / 1000.0 + 6))
    time.sleep(0.5)


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    cache = os.path.join(HERE, "..", "models", "transform.json")
    tc = json.load(open(cache, "r", encoding="utf-8"))
    self_t = int(tc["self_t"], 16)

    def self_xz():
        b = MD.read(pid, self_t, 0xB0, gap=0)
        return (int.from_bytes(b[0x80:0x88], "little", signed=True) / Q,
                int.from_bytes(b[0xA0:0xA8], "little", signed=True) / Q)

    print("[4m] pid=%d seg=%#x+%dMB self_t=%#x self=%s"
          % (pid, SEG_LO, SEG_LEN >> 20, self_t,
             tuple(round(z, 3) for z in self_xz())), flush=True)

    A = floats(pid, SEG_LO, SEG_LEN)
    if A is None:
        print("[4m] 段读失败")
        return 3
    idx = cand_idx(A)
    print("[4m] 段内候选 %d / %d float" % (len(idx), len(A)), flush=True)

    # 拖走我方
    best = (0.0, None)
    for dx, dy, nm in ((340, 0, "E"), (-340, 0, "W"), (0, -340, "N"), (0, 340, "S")):
        p0 = self_xz()
        drag(dx, dy, 1500)
        p1 = self_xz()
        dv = max(abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        print("   %s 位移 %.2f" % (nm, dv), flush=True)
        if dv > best[0]:
            best = (dv, (dx, dy))
    if best[1]:
        drag(*best[1], ms=2400)
    B = floats(pid, SEG_LO, SEG_LEN)
    sx, sz = self_xz()
    print("[4m] 我方已到 (%.3f, %.3f)" % (sx, sz), flush=True)

    tap(72, 504, 0.9)
    tap(1085, 490, 1.8)
    tap(1344, 392, 1.0)
    time.sleep(1.8)
    C = floats(pid, SEG_LO, SEG_LEN)

    def show(tag, X, Y):
        n = min(len(X), len(Y))
        out = []
        for i in idx:
            if i + 2 >= n:
                continue
            d0 = max(abs(Y[i] - X[i]), abs(Y[i + 2] - X[i + 2]))
            if 0.35 < d0 < 40.0:
                out.append((d0, SEG_LO + int(i) * 4,
                            (X[i], X[i + 1], X[i + 2]),
                            (Y[i], Y[i + 1], Y[i + 2])))
        out.sort(reverse=True)
        print("[4m] %s movers=%d" % (tag, len(out)), flush=True)
        for d, a, p0, p1 in out[:14]:
            print("   %#x d=%.2f (%.3f,%.3f,%.3f) -> (%.3f,%.3f,%.3f)"
                  % (a, d, p0[0], p0[1], p0[2], p1[0], p1[1], p1[2]), flush=True)
        return out

    ab = show("A→B 我方移动", A, B)
    bc = show("B→C 对手被拉来", B, C)

    # 找出「B→C 移动到接近我方当前位置」的（= 对手被传送到我方身上）
    print("[4m] B→C 中终点≈我方(%0.3f,%0.3f) 的候选:" % (sx, sz), flush=True)
    near = [(d, a, p0, p1) for d, a, p0, p1 in bc
            if abs(p1[0] - sx) < 0.6 and abs(p1[2] - sz) < 0.6]
    for d, a, p0, p1 in near[:12]:
        print("   ★ %#x d=%.2f from(%.3f,%.3f) -> (%.3f,%.3f)"
              % (a, d, p0[0], p0[2], p1[0], p1[2]), flush=True)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "t": time.time(),
                   "self": [sx, sz], "n_cand": int(len(idx)),
                   "AB": [{"a": "%#x" % a, "d": round(d, 3),
                           "from": list(p0), "to": list(p1)} for d, a, p0, p1 in ab[:80]],
                   "BC": [{"a": "%#x" % a, "d": round(d, 3),
                           "from": list(p0), "to": list(p1)} for d, a, p0, p1 in bc[:80]],
                   "BC_near_self": [{"a": "%#x" % a, "d": round(d, 3),
                                     "from": list(p0), "to": list(p1)}
                                    for d, a, p0, p1 in near[:40]]},
                  f, ensure_ascii=False, indent=1, default=str)
    print("[4m] → %s" % OUT, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
