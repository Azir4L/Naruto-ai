#!/usr/bin/env python
"""pos_v4.py —— 在有 KHActor 实例的段里找角色世界坐标（稳定 + 双向回摆）。

和 pos_v3 的区别（三点都是针对上一轮的失败）：
  1. **范围**：只扫「包含 KHActor / KHPlayerActor 实例」的那几个 rw 段（实测 ~150 MB，
     每趟 10~15 s，不像全量 1.2 GB 那样一趟 85 s）；
  2. **静置稳定判据**：站住不动时连拍两张，值必须不变 —— 这一条能杀掉「环形缓冲 /
     滚动历史」这类每次读都换值的假候选（pos_v3 就栽在这上面）；
  3. **三向验证**：E → W → N，要求 E 与 W 的 x 位移反向、N 的 z 位移显著，
     这样既排除「单一轴随机的噪声」，也确认了坐标系方向。

用法：
    py pos_v4.py --run           # 定位并写 models/pos_field.json
    py pos_v4.py --run --show 30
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
import panel as P
import relaunch as R
import khop
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "pos_field.json")

BOX_X = (-14.0, 14.0)
BOX_Y = (-8.0, 8.0)
BOX_Z = (-10.0, 10.0)
# 静置稳定：两张快照的差必须为 0（浮点完全相同）
IDLE_EPS = 1e-6


def actor_segs(pid):
    """返回包含 KHActor / KHPlayerActor 实例的 rw 段列表。"""
    addrs = []
    for cls in ("KHActor", "KHPlayerActor"):
        try:
            _k, insts = khop.klass_of(cls)
            addrs.extend(insts)
        except Exception:
            pass
    if not addrs:
        return []
    txt = R.su("cat /proc/%d/maps" % pid).stdout or ""
    segs = []
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 2 or "rw" not in parts[1][:2]:
            continue
        try:
            lo, hi = [int(x, 16) for x in parts[0].split("-")]
        except Exception:
            continue
        if any(lo <= a < hi for a in addrs):
            if (lo, hi) not in segs:
                segs.append((lo, hi))
    return segs


def scan(rd, lo, hi, chunk_mb=4):
    """numpy 向量化三元组扫描：返回 {addr: (x,y,z)}"""
    out = {}
    CH = chunk_mb * 1024 * 1024
    base = lo
    while base < hi:
        n = min(CH, hi - base)
        try:
            buf, _bad = rd.read_block(base, n)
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
                  (z > BOX_Z[0]) & (z < BOX_Z[1]))
            idx = np.nonzero(ok)[0]
            for i in idx:
                a = base + int(i) * 4
                out[a] = (float(x[i]), float(y[i]), float(z[i]))
        base += n
    return out


def snap(rd, segs):
    d = {}
    for lo, hi in segs:
        d.update(scan(rd, lo, hi))
    # 只要 4 字节对齐
    return d


def mv(act, i, s=1.10, settle=0.75):
    act.send("move %d" % i)
    time.sleep(s)
    act.send("release")
    time.sleep(settle)


def run(show=20):
    rd = S.reader()
    pid = S._pid_int()
    segs = actor_segs(pid)
    if not segs:
        raise SystemExit("找不到含 KHActor 实例的 rw 段")
    mb = sum(h - l for l, h in segs) / 1048576.0
    print("[v4] pid=%d 段 %d 个 %.1f MB" % (pid, len(segs), mb))
    for lo, hi in segs:
        print("      %#x-%#x  %.1f MB" % (lo, hi, (hi - lo) / 1048576.0))

    act = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)

    t0 = time.time()
    A0 = snap(rd, segs)
    print("[v4] A0 %d 槽 (%.1fs)" % (len(A0), time.time() - t0))

    time.sleep(1.0)
    t0 = time.time()
    A1 = snap(rd, segs)
    print("[v4] A1 %d 槽 (%.1fs)" % (len(A1), time.time() - t0))

    # 静置稳定子集
    stable = set()
    for a in set(A0) & set(A1):
        p0, p1 = A0[a], A1[a]
        if max(abs(p0[i] - p1[i]) for i in range(3)) <= IDLE_EPS:
            stable.add(a)
    print("[v4] 静置稳定 %d 个（A0=%d）" % (len(stable), len(A0)))

    mv(act, 2)                      # E
    B = snap(rd, segs)
    mv(act, 6)                      # W
    C = snap(rd, segs)
    mv(act, 0)                      # N
    D = snap(rd, segs)

    best = []
    for a in stable & set(B) & set(C) & set(D):
        p0, p1, p2, p3 = A1[a], B[a], C[a], D[a]
        dxe = p1[0] - p0[0]
        dxw = p2[0] - p1[0]
        dzn = p3[2] - p2[2]
        if abs(dxe) < 0.30 or abs(dxw) < 0.30:
            continue
        if dxe * dxw >= 0:          # E 与 W 必须反向
            continue
        # 走 E 时 y/z 不该大幅跳（允许小抖动）
        if abs(p1[1] - p0[1]) > 0.45 or abs(p1[2] - p0[2]) > 1.2:
            continue
        if abs(p2[1] - p1[1]) > 0.45 or abs(p2[2] - p1[2]) > 1.2:
            continue
        if abs(dzn) < 0.30:         # 走 N 必须让 z 变
            continue
        score = abs(dxe) + abs(dxw) + abs(dzn)
        best.append((score, a, p0, p1, p2, p3))

    best.sort(key=lambda r: -r[0])
    print("[v4] 三向验证通过 %d 个" % len(best))
    for sc, a, p0, p1, p2, p3 in best[:show]:
        print("   %#x  score=%.2f" % (a, sc))
        print("      reset %s" % [round(v, 3) for v in p0])
        print("      E     %s" % [round(v, 3) for v in p1])
        print("      W     %s" % [round(v, 3) for v in p2])
        print("      N     %s" % [round(v, 3) for v in p3])
    if not best:
        raise SystemExit("没有候选")

    self_t = best[0][1]
    me = best[0][2]

    # 找对手：复位后「改变敌人位置」，位移明显且落到 self 附近
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)
    E0 = snap(rd, segs)
    P.summon_enemy()
    time.sleep(2.0)
    E1 = snap(rd, segs)
    cand = None
    for a in set(E0) & set(E1):
        if a == self_t:
            continue
        q0, q1 = E0[a], E1[a]
        d = ((q1[0] - q0[0]) ** 2 + (q1[1] - q0[1]) ** 2 + (q1[2] - q0[2]) ** 2) ** 0.5
        if d < 0.8:
            continue
        near = ((q1[0] - me[0]) ** 2 + (q1[2] - me[2]) ** 2) ** 0.5
        if near > 2.0:
            continue
        if cand is None or near < cand[0]:
            cand = (near, a, q0, q1, d)
    if cand is None:
        raise SystemExit("没找到 opp")

    print("[v4] self=%#x %s" % (self_t, [round(v, 3) for v in me]))
    print("[v4] opp =%#x %s  near=%.2f" %
          (cand[1], [round(v, 3) for v in cand[3]], cand[0]))

    data = {"pid": pid, "self_t": hex(self_t), "opp_t": hex(cand[1]),
            "self": list(me), "opp": list(cand[3]), "t": time.time()}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("[v4] 已写 %s" % CACHE)
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--show", type=int, default=20)
    a = ap.parse_args()
    run(show=a.show)


if __name__ == "__main__":
    main()
