"""严格版：找「9 槽位按固定 stride 连续排列」的配置表（全程本地比对，零额外往返）。

上一版两个问题：
  1. `hitbox_find.py` 只按值域比对，命中的全是动画曲线（半径振荡曲线峰值 3.90
     恰好落在 c3c2/c3a 容差内）。
  2. `read_f32` 一次只能带约 500 个地址（设备侧行长度上限）→ 22 万探针只读回 512。

现在改成 **整段读进 numpy，本地做 stride 验证**：
  每段一次 `block_bin` → 找 `skill1(2.468)` 的全部索引 → 对每个 stride s
  直接在数组上检查 `x[i+s]≈skill2`、`x[i+2s]≈skill3` … 完全不发额外请求。

判据：命中 ≥MIN_HIT 个槽位且**顺序一致**（skill1→skill2→skill3→…）。

用法：
    py hitbox_stride.py                  # 全 rw 段，约 45~70 s
    py hitbox_stride.py --top 20 --min-hit 4
    py hitbox_stride.py --show
    py hitbox_stride.py --lo 0x780d000000 --hi 0x780e000000
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import nrt_state as S
import relaunch as R
from hitbox_find import segs, measured, MAXB

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "hitbox_stride.json")

ORDER = ["skill1", "skill2", "skill3", "c1a", "c1c2", "c2a", "c3c2", "c3a"]
STRIDES = [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 64, 72, 80, 96, 112, 128]
TOL = 0.030


def match_one(x, val, tol):
    return np.abs(x - val) <= tol


def verify_seg(x, base_addr, meas, strides, min_hit, rows):
    """在一段 float 数组里做 stride 验证；命中写进 rows。

    种子总数很小（全进程才 5000 量级），直接逐种子逐 stride 走 Python 循环即可，
    逻辑简单到不会写错。
    """
    idxs = np.nonzero(match_one(x, meas[ORDER[0]], TOL))[0]
    if idxs.size == 0:
        return 0
    n = x.size
    before = len(rows)
    for i0 in idxs:
        i = int(i0)
        for s in strides:
            if i + s * (len(ORDER) - 1) >= n:
                break
            items = [(ORDER[0], float(x[i]))]
            for k in range(1, len(ORDER)):
                v = float(x[i + s * k])
                if abs(v - meas[ORDER[k]]) <= TOL:
                    items.append((ORDER[k], v))
            if len(items) >= min_hit:
                rows.append({
                    "base": base_addr + i * 4,
                    "stride": s,
                    "n": len(items),
                    "names": [t[0] for t in items],
                    "items": [{"name": t[0],
                               "addr": "0x%x" % (base_addr + (i + s * ORDER.index(t[0])) * 4),
                               "v": round(t[1], 4)} for t in items],
                })
    return len(rows) - before


def show(path=OUT):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    print("pid %s  mb %.1f  种子 %s  行 %d"
          % (d.get("pid"), d.get("mb", 0), d.get("seeds", 0), len(d.get("rows", []))))
    for r in d.get("rows", [])[:20]:
        print("  0x%-14x stride=%-3d  %d/%d  %s"
              % (r["base"], r["stride"], r["n"], len(ORDER), ",".join(r["names"])))
        for it in r["items"]:
            print("      %-6s %s  %.4f" % (it["name"], it["addr"], it["v"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--min-hit", type=int, default=3)
    ap.add_argument("--lo", default=None)
    ap.add_argument("--hi", default=None)
    args = ap.parse_args()

    if args.show:
        show()
        return

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = int(S._pid_int())
    if rd.pid() != pid:
        rd.set_pid(pid)

    meas = measured()
    if args.lo and args.hi:
        sl = [(int(args.lo, 16), int(args.hi, 16), "rw-p", "manual")]
    else:
        sl = segs(pid)
    total = sum(b - a for a, b, _p, _n in sl)
    print("pid %d  扫 %d 段 / %.1f MB  种子 %s=%.3f  步长 %d 种"
          % (pid, len(sl), total / 1048576.0, ORDER[0], meas[ORDER[0]], len(STRIDES)))

    t0 = time.time()
    rows = []
    seeds_total = 0
    for lo, hi, _p, _nm in sl:
        a = lo
        while a < hi:
            nbytes = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nbytes)
            except Exception:
                a += nbytes
                continue
            if not buf or len(buf) < 64:
                a += nbytes
                continue
            x = np.frombuffer(buf, dtype=np.float32, count=len(buf) // 4).astype(np.float64)
            seeds_total += int(match_one(x, meas[ORDER[0]], TOL).sum())
            verify_seg(x, a, meas, STRIDES, args.min_hit, rows)
            a += nbytes
        print("  0x%-12x-0x%-12x %6.1f MB  种子 %d  行 %d  (%.0fs)"
              % (lo, hi, (hi - lo) / 1048576.0, seeds_total, len(rows), time.time() - t0),
              flush=True)

    rows.sort(key=lambda r: (-r["n"], r["base"]))
    print("\n=== 候选 %d 条（命中 ≥%d 个槽位且顺序一致）===" % (len(rows), args.min_hit))
    for r in rows[:args.top]:
        print("  0x%-14x stride=%-3d  %d/%d  %s"
              % (r["base"], r["stride"], r["n"], len(ORDER), ",".join(r["names"])))
        for it in r["items"]:
            print("      %-6s %s  %.4f" % (it["name"], it["addr"], it["v"]))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "ts": time.time(), "mb": round(total / 1048576.0, 1),
                   "seeds": seeds_total, "meas": meas, "rows": rows[:400]},
                  f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
