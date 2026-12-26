"""在内存里找「技能/判定框配置表」—— 9 槽位范围一次性定位。

思路：`models/range_cal.json` 是我们**实测**出来的命中半径（skill1 2.468、
skill2 3.84、skill3 2.76、c3c2/c3a 3.85 …）。游戏客户端要拿这些数去建判定框，
所以内存里必定有一份（或几份）与之相近的 float32。**如果同一块 512 字节里
同时出现两个以上不同槽位的值，那就是配置表**，比逐槽位试打快得多。

判据分两档：
  TRIPLE  同一 512 字节窗内命中 ≥1 个值 —— 记下来，按窗聚合
  PAIR    同一 512 字节窗内命中 ≥2 个**不同**槽位的值 —— 强候选（配置表）

用法：
    py hitbox_find.py                 # 全 rw 段扫，约 40~90 s
    py hitbox_find.py --lo 0x780d000000 --hi 0x780e000000
    py hitbox_find.py --no-pair       # 只看单值命中
    py hitbox_find.py --show          # 读上次结果
    py hitbox_find.py --dump 0x....   # dump 命中窗原始 float
"""
import argparse
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import nrt_state as S
import relaunch as R

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "hitbox_field.json")
RANGE = os.path.join(MODELS, "range_cal.json")

# 实测值 → 槽位名（值本身有 ±0.02 测量误差，容差见 TOL）
MEAS = {
    "skill1": 2.468,
    "skill2": 3.840,
    "skill3": 2.760,
    "c1a": 3.000,
    "c1c2": 1.040,
    "c2a": 0.900,
    "c3c2": 3.850,
    "c3a": 3.850,
}
TOL = 0.035          # 相对容差（0.035 → 2.468 允许 2.433~2.503）
WIN = 512            # 聚类窗口（字节）
MAXB = 256 * 1024


def measured():
    """优先用 range_cal.json 的实测值覆盖。"""
    m = dict(MEAS)
    try:
        with open(RANGE, "r", encoding="utf-8") as f:
            j = json.load(f)
        for k, v in (j.get("skills") or {}).items():
            if v.get("max_hit"):
                m[k] = float(v["max_hit"])
    except Exception:
        pass
    return m


def segs(pid):
    """所有 rw 匿名段（>= 1 MB），与 pos_rebuild 用同一套解析。"""
    out = R.su("cat /proc/%d/maps" % int(pid)).stdout or ""
    segs_ = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        if len(p) > 5 and p[5].startswith("/"):
            continue
        try:
            lo_s, hi_s = p[0].split("-")
            lo, hi = int(lo_s, 16), int(hi_s, 16)
        except Exception:
            continue
        if hi - lo >= 1 << 20:
            segs_.append((lo, hi, p[1], p[5] if len(p) > 5 else ""))
    segs_.sort()
    return segs_


def scan(rd, lo, hi, targets):
    """返回 [(addr, name, value)]，targets = [(name, val, tol_abs)]。"""
    hits = []
    a = lo
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            buf = rd.block_bin(a, n)
        except Exception:
            a += n
            continue
        if not buf or len(buf) < 16:
            a += n
            continue
        x = np.frombuffer(buf, dtype=np.float32, count=len(buf) // 4).astype(np.float64)
        for name, val, ta in targets:
            idx = np.nonzero(np.abs(x - val) <= ta)[0]
            for i in idx:
                hits.append((a + int(i) * 4, name, float(x[i])))
        a += n
    return hits


def cluster(hits, win=WIN):
    """按地址窗聚类；同窗内不同槽位数 >=2 的排前面。"""
    hits.sort()
    out, cur = [], []
    for h in hits:
        if cur and h[0] - cur[0][0] > win:
            out.append(cur)
            cur = []
        cur.append(h)
    if cur:
        out.append(cur)
    rows = []
    for c in out:
        names = sorted({h[1] for h in c})
        rows.append({
            "lo": min(h[0] for h in c),
            "hi": max(h[0] for h in c),
            "n": len(c),
            "names": names,
            "items": [{"addr": "0x%x" % h[0], "name": h[1], "v": round(h[2], 4)}
                      for h in c],
        })
    rows.sort(key=lambda r: (-len(r["names"]), -r["n"], r["lo"]))
    return rows


def show(path=OUT):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    print("pid %s  扫描 %.1f MB  命中 %d  窗 %d"
          % (d.get("pid"), d.get("mb", 0), d.get("hits", 0), len(d.get("rows", []))))
    for r in d.get("rows", [])[:20]:
        print("  0x%-14x .. 0x%-14x  %2d 个  %s"
              % (r["lo"], r["hi"], r["n"], ",".join(r["names"])))
        for it in r["items"][:6]:
            print("      %s  %-6s %.4f" % (it["addr"], it["name"], it["v"]))


def dump(rd, addr, span=768):
    a0 = max(0, addr - span // 2)
    buf = rd.block_bin(a0, span)
    n = len(buf) // 4
    v = struct.unpack_from("<%df" % n, buf, 0)
    print("dump 0x%x .. 0x%x" % (a0, a0 + span))
    for i in range(0, n, 4):
        base = a0 + i * 4
        row = v[i:i + 4]
        if not any(abs(x) > 1e-6 for x in row):
            continue
        print("  0x%x  %s" % (base, "  ".join("%12.4f" % x for x in row)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default=None)
    ap.add_argument("--hi", default=None)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--dump", default=None)
    ap.add_argument("--no-pair", action="store_true")
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = int(S._pid_int())
    if rd.pid() != pid:
        rd.set_pid(pid)

    if args.show:
        show()
        return
    if args.dump:
        dump(rd, int(args.dump, 16))
        return

    meas = measured()
    targets = [(k, v, max(0.008, v * TOL)) for k, v in meas.items()]
    print("pid %d  目标 %d 个值：%s"
          % (pid, len(targets), "  ".join("%s=%.3f" % (k, v) for k, v in meas.items())))

    if args.lo and args.hi:
        sl = [(int(args.lo, 16), int(args.hi, 16), "rw-p", "manual")]
    else:
        sl = segs(pid)
    total = sum(b - a for a, b, _p, _n in sl)
    print("扫 %d 段 / %.1f MB …" % (len(sl), total / 1048576.0), flush=True)

    t0 = time.time()
    allh = []
    for lo, hi, _p, nm in sl:
        allh += scan(rd, lo, hi, targets)
        print("  0x%x-0x%x  %.1f MB  累计命中 %d  (%.0fs)"
              % (lo, hi, (hi - lo) / 1048576.0, len(allh), time.time() - t0), flush=True)

    rows = cluster(allh)
    if args.no_pair:
        rows = [r for r in rows if len(r["names"]) == 1]
    pair = [r for r in rows if len(r["names"]) >= 2]
    print("\n窗数 %d，其中「同窗多槽位」%d 个" % (len(rows), len(pair)))
    for r in rows[:args.top]:
        print("  0x%-13x  n=%-3d  %s" % (r["lo"], r["n"], ",".join(r["names"])))
        for it in r["items"][:5]:
            print("      %s  %-6s %.4f" % (it["addr"], it["name"], it["v"]))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "ts": time.time(), "mb": round(total / 1048576.0, 1),
                   "hits": len(allh), "meas": meas, "rows": rows},
                  f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
