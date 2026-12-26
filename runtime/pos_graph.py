#!/usr/bin/env python
"""pos_graph.py —— 从 HealthBar 对象出发，沿指针图爬 2 层，找跟着走位变动的坐标三元组。

为什么从 HealthBar 出发
----------------------
`models/hp_field.json` / `nrt_state` 已经稳稳拿到双方 HealthBar 的基址
（`bases` 里两个地址，一份我方一份对手），而且它和角色的生命周期一致。
HealthBar 对象里有 **131 个指针**（实测 0x73a0ffae5160 → 131 个、0x73a240393160 → 114 个），
其中一个必然指向 PlayerActor / Transform。

之前直接扫全堆（7000 万～1 亿个三元组）既慢又会被特效污染；
从 HealthBar 爬指针，总读取量只有
    131 个一层对象 × 0x400 + 一层对象里的指针数 × 0x400 ≈ 几 MB，
一次几十毫秒，也不会有 libhoudini 崩溃风险。

判据：A 快照 → 按 E 走 → B 快照，同一个 (对象地址, 偏移) 上的三元组
      必须位移 > 0.4 且至少一端落在角色地面带 y∈[-3.6,-1.6]。

用法
----
    py pos_graph.py --find            # 找 self
    py pos_graph.py --find --opp      # 找 opp
    py pos_graph.py --check
"""
import os
import sys
import json
import time
import struct
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CACHE = os.path.join(HERE, "..", "models", "pos_graph.json")
GROUND = (-3.6, -1.6)
BOX = ((-12.0, 12.0), (-8.0, 8.0))
PTR_LO, PTR_HI = 0x700000000000, 0x7FFFFFFFFFFF
OBJ_BYTES = 0x400
MAX_DEPTH = 2


def ptrs_of(rd, addr, n=OBJ_BYTES):
    """返回 [(off, target)]。"""
    buf, _ = rd.read_block(addr, n)
    u = np.frombuffer(buf, dtype=np.uint64)[: n // 8]
    out = []
    for i, v in enumerate(u):
        v = int(v)
        if PTR_LO <= v <= PTR_HI:
            out.append((i * 8, v))
    return out


def triples_of(rd, addr):
    """在一个对象范围内枚举所有地面带 float 三元组，返回 {绝对地址: (x,y,z)}。"""
    try:
        buf, _ = rd.read_block(addr, OBJ_BYTES)
    except Exception:
        return {}
    f = np.frombuffer(buf, dtype=np.float32)
    if len(f) < 3:
        return {}
    a, b, c = f[:-2], f[1:-1], f[2:]
    ok = (np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
          & (b >= GROUND[0]) & (b <= GROUND[1])
          & (a >= BOX[0][0]) & (a <= BOX[0][1])
          & (c >= BOX[1][0]) & (c <= BOX[1][1])
          & (np.abs(a) > 1e-3))
    idx = np.nonzero(ok)[0]
    return {addr + int(i) * 4: (float(a[i]), float(b[i]), float(c[i])) for i in idx}


def crawl(rd, roots):
    """从 roots 出发爬 MAX_DEPTH 层，返回 {object_addr: set(next_addrs)}。"""
    seen = {}
    frontier = list(roots)
    for depth in range(MAX_DEPTH + 1):
        nxt = []
        for a in frontier:
            if a in seen:
                continue
            try:
                ps = ptrs_of(rd, a)
            except Exception:
                ps = []
            seen[a] = [t for _, t in ps]
            nxt.extend(t for _, t in ps)
        frontier = nxt[:4000]
    return seen


def snap_graph(rd, roots):
    graph = crawl(rd, roots)
    out = {}
    for a in graph:
        out.update(triples_of(rd, a))
    return out, len(graph)


def mv(act, idx, s=1.2):
    act.send("move %d" % idx)
    time.sleep(s)
    act.send("release")
    time.sleep(0.5)


def diff(A, B, dmin=0.4):
    out = []
    for k in set(A) & set(B):
        a, b = A[k], B[k]
        d = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
        if d >= dmin:
            out.append((k, a, b, d))
    out.sort(key=lambda t: -t[3])
    return out


def roots_of(pid):
    import nrt_state as S
    rec = S.load() or {}
    rs = []
    for key in ("bases",):
        for b in rec.get(key, []) or []:
            rs.append(int(b, 16) if isinstance(b, str) else int(b))
    # 兜底：从血量字段自己推 HC 基址
    for key in ("self_cur", "opp_cur"):
        v = rec.get(key)
        if v:
            v = int(v, 16) if isinstance(v, str) else int(v)
            rs.append(v - 0x18)
    return sorted(set(rs))


def find(pid, rd, opp=False, verbose=True):
    import relaunch as R
    from nrtnet import ActClient
    act = ActClient()
    roots = roots_of(pid)
    if not roots:
        print("!! 拿不到 HealthBar 基址，先跑 nrt_state.py --locate")
        return []

    if opp:
        import panel as P
        A, na = snap_graph(rd, roots)
        P.summon_enemy()
        time.sleep(1.0)
        B, nb = snap_graph(rd, roots)
        tag = "opp"
    else:
        R.tap(1024, 88)
        time.sleep(1.7)
        mv(act, 6)                  # 退离 +x 板边
        A, na = snap_graph(rd, roots)
        mv(act, 2)                  # E
        B, nb = snap_graph(rd, roots)
        tag = "self"

    cand = diff(A, B)
    if verbose:
        print("[graph] %s: 对象 %d/%d 个，三元组 %d/%d，位移候选 %d 个"
              % (tag, na, nb, len(A), len(B), len(cand)))
        for k, a, b, d in cand[:12]:
            print("   0x%x  (%0.2f,%0.2f,%0.2f) -> (%0.2f,%0.2f,%0.2f)  d=%.2f"
                  % (k, a[0], a[1], a[2], b[0], b[1], b[2], d))
    return cand[:12]


def save(rows, side):
    d = {}
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            d = {}
    d[side] = [{"addr": hex(k), "a": list(a), "b": list(b), "d": d0}
               for k, a, b, d0 in rows]
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[graph] 写入 %s" % CACHE)


def check():
    import nrt_state as S
    pid = S._pid_int()
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    rd.set_pid(pid)
    if not os.path.exists(CACHE):
        print("!! 还没有缓存")
        return
    d = json.load(open(CACHE, encoding="utf-8"))
    for side in ("self", "opp"):
        for row in d.get(side, [])[:6]:
            try:
                buf, _ = rd.read_block(int(row["addr"], 16), 12)
                x, y, z = struct.unpack("<3f", buf)
                print("  %-4s %s  (%7.2f, %7.2f, %7.2f)" % (side, row["addr"], x, y, z))
            except Exception as e:
                print("  %-4s %s  失败 %s" % (side, row["addr"], str(e)[:40]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--opp", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    if a.check:
        check()
        return

    import nrt_state as S
    pid = S._pid_int()
    if not pid:
        print("!! 游戏不在前台")
        return
    rd = S.reader()
    rd.set_pid(pid)
    print("[graph] pid=%d  roots=%s" % (pid, [hex(x) for x in roots_of(pid)]))

    if a.opp or a.both:
        save(find(pid, rd, opp=True), "opp")
    if a.find or a.both or not a.opp:
        save(find(pid, rd, opp=False), "self")


if __name__ == "__main__":
    main()
