#!/usr/bin/env python
"""pos_v3.py —— 不依赖 nrtunity 结构判据的坐标定位（暴力三元组法）。

为什么要换方法
--------------
`nrtunity --scan --loose --arena` 要求「Quaternion(4) + Vector3 + Vector3 scale」
这一整套结构，且 quaternion 必须近似归一化。实测在训练场扫出 12.8 万个候选，
但**移动前后对比时没有任何一个候选位移**（movers 全是 0/1 网格缩放值）——
真正的角色 Transform 根本不在这批候选里。

本脚本换成「不假设结构」的暴力扫描：
  1. 只在 **fighter table 所在的那几个 rw 段**里扫（约 100~200 MB，一趟 2~4 s，不会崩）；
  2. 对每个 4 字节对齐位置 o，把 [o, o+4, o+8] 当 (x, y, z) 三个 float32；
  3. 保留「三分量都落在决斗场包围盒内、且都不是网格值、且不全为 0」的位置；
  4. 复位 → 快照 A → move E → 快照 B → move W → 快照 C；
  5. 判据：A→B 与 B→C 的 x 位移方向相反且都 ≥ 0.5，y/z 变化 < 0.6。

用法
----
    py pos_v3.py --run            # 完整定位，结果写 models/pos_field.json 并打印
    py pos_v3.py --dump 20        # 只看候选中位移最大的 20 个（不落盘）
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
import panel as P
import relaunch as R
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "pos_field.json")

# 决斗场包围盒（官方：X 10 身位、Y 4 身位；留余量）
BOX_X = (-12.0, 12.0)
BOX_Y = (-8.0, 8.0)
BOX_Z = (-8.0, 8.0)
GRID = {0.0, 0.25, 0.5, 0.7, 0.71, 1.0}


def _irregular3(x, y, z):
    n = 0
    for v in (x, y, z):
        if round(abs(v), 2) not in GRID:
            n += 1
    return n


def _in_box(x, y, z):
    return (BOX_X[0] < x < BOX_X[1] and BOX_Y[0] < y < BOX_Y[1]
            and BOX_Z[0] < z < BOX_Z[1])


def segs_of(pid, addrs=None, min_mb=48.0, max_mb=260.0):
    """返回待扫的 rw 段。

    真角色 Transform 不在 fighter table 所在的 arena 段里（已实测），
    而在 Unity 的大堆段（上次命中的 self_t 0x7da77a8b1e40 就落在
    0x7da770000000-0x7da77d000000 这 208 MB 段）。所以按「匿名、够大、
    但又不至于一读就崩」来挑段，跳过 /dev、jit、gralloc 等。
    """
    out = []
    try:
        txt = R.su("cat /proc/%d/maps" % pid).stdout or ""
    except Exception:
        return out
    SKIP = ("/dev/", "dalvik", "gralloc", "EGL", "jit", "media", "vdso",
            "vvar", "(deleted)", "ashmem", "memfd", "[vvar", "[vectors")
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        perms = parts[1]
        if "r" not in perms or "w" not in perms:
            continue
        name = parts[5] if len(parts) > 5 else ""
        if any(k in name for k in SKIP):
            continue
        try:
            lo_s, hi_s = parts[0].split("-")
            lo, hi = int(lo_s, 16), int(hi_s, 16)
        except Exception:
            continue
        mb = (hi - lo) / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        if (lo, hi) not in out:
            out.append((lo, hi))
    return out


def fighter_bases():
    """从 models/hp_field.json 拿 self/opp 的 table base；同进程内有效。"""
    try:
        d = json.load(open(os.path.join(MODELS, "hp_field.json"), encoding="utf-8"))
        cur = [int(d["self_cur"]), int(d["opp_cur"])]
        return [c - 0x18 for c in cur]
    except Exception:
        return []


def scan(rd, lo, hi, chunk_mb=8):
    """暴力三元组扫描（numpy 向量化），返回 [(addr, x, y, z)]。"""
    import numpy as np
    out = []
    CH = chunk_mb * 1024 * 1024
    base = lo
    while base < hi:
        n = min(CH, hi - base)
        try:
            buf, bad = rd.read_block(base, n)
        except Exception:
            base += n
            continue
        cnt = len(buf) // 4
        if cnt < 8:
            base += n
            continue
        arr = np.frombuffer(buf[: cnt * 4], dtype=np.float32)
        x = arr[:-2]
        y = arr[1:-1]
        z = arr[2:]
        with np.errstate(invalid="ignore"):
            ok = ((x > BOX_X[0]) & (x < BOX_X[1]) &
                  (y > BOX_Y[0]) & (y < BOX_Y[1]) &
                  (z > BOX_Z[0]) & (z < BOX_Z[1]) &
                  ~((x == 0) & (y == 0) & (z == 0)))
            if ok.any():
                idx = np.nonzero(ok)[0]
                for i in idx:
                    xs, ys, zs = float(x[i]), float(y[i]), float(z[i])
                    if _irregular3(xs, ys, zs) < 2:
                        continue
                    out.append((base + int(i) * 4, xs, ys, zs))
        base += n
    return out


def snap(rd, segs):
    d = {}
    for lo, hi in segs:
        for a, x, y, z in scan(rd, lo, hi):
            d[a] = (x, y, z)
    return d


def move(act, i, s=1.10):
    act.send("move %d" % i)
    time.sleep(s)
    act.send("release")
    time.sleep(0.65)


def run(dump=0):
    rd, pid = S.reader(), S._pid_int()
    bases = fighter_bases()
    if not bases:
        print("[pos_v3] 警告：models/hp_field.json 没有 fighter base，仍继续（只靠 Unity 大段）")
    segs = segs_of(pid)
    if not segs:
        raise SystemExit("找不到合适的 rw 段")
    total = sum(h - l for l, h in segs) / 1048576.0
    print("[pos_v3] pid=%d 待扫段 %d 个 / %.1f MB" % (pid, len(segs), total))
    for lo, hi in segs:
        print("        %#x-%#x  %.1f MB" % (lo, hi, (hi - lo) / 1048576.0))

    act = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)
    t0 = time.time()
    A = snap(rd, segs)
    print("[pos_v3] A 候选 %d (%.1fs)" % (len(A), time.time() - t0))

    move(act, 2)                       # E
    t0 = time.time()
    B = snap(rd, segs)
    print("[pos_v3] B 候选 %d (%.1fs)" % (len(B), time.time() - t0))

    move(act, 6)                       # W 退回
    t0 = time.time()
    C = snap(rd, segs)
    print("[pos_v3] C 候选 %d (%.1fs)" % (len(C), time.time() - t0))

    rows = []
    for a in set(A) & set(B) & set(C):
        p0, p1, p2 = A[a], B[a], C[a]
        dx1, dy1, dz1 = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        dx2, dy2, dz2 = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
        if dx1 * dx2 >= 0:
            continue
        if abs(dx1) < 0.5 or abs(dx2) < 0.5:
            continue
        if abs(dy1) > 0.6 or abs(dy2) > 0.6:
            continue
        if abs(dz1) > 3.0 or abs(dz2) > 3.0:
            continue
        rows.append((abs(dx1) + abs(dx2), a, p0, p1, p2))
    rows.sort(key=lambda r: -r[0])

    print("[pos_v3] 双向回摆候选 %d 个" % len(rows))
    show = rows[:max(dump, 10)]
    for tot, a, p0, p1, p2 in show:
        print("   %#x  %s -> %s -> %s  |Δx|sum=%.2f"
              % (a, [round(v, 2) for v in p0], [round(v, 2) for v in p1],
                 [round(v, 2) for v in p2], tot))
    if dump:
        return rows
    if not rows:
        raise SystemExit("没有候选：确认角色真的在走（帧差 > 20）")

    self_t = rows[0][1]
    me = rows[0][3]

    # opp：复位后「改变敌人位置」，找位移 > 1.0 且传后贴近 self 的
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)
    D = snap(rd, segs)
    P.summon_enemy()
    time.sleep(2.0)
    E = snap(rd, segs)
    best = None
    for a in set(D) & set(E):
        if a == self_t:
            continue
        q0, q1 = D[a], E[a]
        mv = ((q1[0] - q0[0]) ** 2 + (q1[1] - q0[1]) ** 2 + (q1[2] - q0[2]) ** 2) ** 0.5
        if mv < 1.0:
            continue
        near = ((q1[0] - me[0]) ** 2 + (q1[2] - me[2]) ** 2) ** 0.5
        if near > 1.5:
            continue
        if best is None or near < best[0]:
            best = (near, a, q0, q1, mv)
    if best is None:
        raise SystemExit("没找到 opp")
    print("[pos_v3] opp  %#x  %s -> %s  moved=%.2f near=%.2f"
          % (best[1], [round(v, 2) for v in best[2]],
             [round(v, 2) for v in best[3]], best[4], best[0]))

    data = {"pid": pid, "self_t": hex(self_t), "opp_t": hex(best[1]),
            "self": list(me), "opp": list(best[3]), "t": time.time()}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("[pos_v3] 已保存 → %s" % CACHE)
    print(json.dumps(data, ensure_ascii=False))
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--dump", type=int, default=0)
    args = ap.parse_args()
    run(dump=args.dump)


if __name__ == "__main__":
    main()
