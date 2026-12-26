#!/usr/bin/env python
"""pos_actor.py —— 在 KHPlayerActor 实例内部按「同一个偏移」找世界坐标。

思路（换掉前三版的暴力全堆扫描）
--------------------------------
前三条路线（pos_v3/v4/v5）都是在整段匿名堆里找 float 三元组，噪声极大：
一千万个候选里绝大多数是渲染缓冲、环形历史、相机插值，靠「移动前后变化」
根本筛不干净，而且扫 1 GB 会挤爆 libhoudini 转译缓存。

B 站视频给出 `KHPlayerActor[]` 这个类名是对的（实测内存里 293 个实例），
只是这个版本的字段偏移和视频不同。所以正确的收敛方式是：

  1. 只读 KHPlayerActor 的实例（几百个），每个读 0x1000 字节 —— 总共 ~3 MB，
     一趟 50 ms，完全不会崩；
  2. 对**所有实例取同一个偏移**，看这个偏移上的 float 三元组是否
     「原地不动时完全不变化」且「走 E 时 x 变大、走 W 时 x 变小」；
  3. 因为坐标字段在同类对象里必然同偏移，这一步把候选数从千万级压到
     「偏移数」级别（0x1000/4 = 1024 个），逐个验证即可。

用法
----
    py pos_actor.py --scan          # 扫一遍，打印通过三向验证的偏移
    py pos_actor.py --save          # 通过后写入 models/pos_field.json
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
import act_guard
import khop

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "pos_field.json")

WIN = 0x1000          # 每个实例读这么多字节
ALIGN = 4
BOX_X = (-14.0, 14.0)
BOX_Y = (-6.0, 4.0)
BOX_Z = (-12.0, 12.0)


def instances():
    """KHPlayerActor 的实例地址（含 KHActor 兜底）。"""
    _k, insts = khop.klass_of("KHPlayerActor")
    if not insts:
        _k2, insts = khop.klass_of("KHActor")
    return insts


def read_win(rd, base, n=WIN):
    try:
        buf, _bad = rd.read_block(base, n)
    except Exception:
        return None
    if len(buf) < n:
        return None
    return np.frombuffer(buf[: n - (n % 4)], dtype=np.float32).copy()


def snap(rd, insts):
    """{inst_addr: float32 ndarray(WIN/4)}"""
    out = {}
    for a in insts:
        v = read_win(rd, a)
        if v is not None:
            out[a] = v
    return out


def mv(act, i, s=1.05, settle=0.75):
    act.send("move %d" % i)
    time.sleep(s)
    act.send("release")
    time.sleep(settle)


def triples_at(insts_snap, off):
    """取所有实例在 off 处的 (x,y,z) 三元组，返回 {inst: (x,y,z)}"""
    out = {}
    idx = off // 4
    for a, v in insts_snap.items():
        if idx + 2 >= len(v):
            continue
        x, y, z = float(v[idx]), float(v[idx + 1]), float(v[idx + 2])
        if not (BOX_X[0] < x < BOX_X[1] and BOX_Y[0] < y < BOX_Y[1]
                and BOX_Z[0] < z < BOX_Z[1]):
            continue
        out[a] = (x, y, z)
    return out


def scan():
    pid = S._pid_int()
    if not pid:
        raise SystemExit("游戏没在跑")
    insts = instances()
    if not insts:
        raise SystemExit("找不到 KHPlayerActor 实例")
    print("[actor] pid=%d 实例 %d 个" % (pid, len(insts)))

    act = act_guard.ensure()
    rd = S.reader()

    R.tap(*P.HUD_RESET)
    time.sleep(2.0)

    A0 = snap(rd, insts)
    time.sleep(0.9)
    A1 = snap(rd, insts)
    print("[actor] 读到 %d / %d 个实例" % (len(A0), len(insts)))

    mv(act, 6)                    # 先退到中间，避免贴板边
    mv(act, 6)
    B = snap(rd, insts)
    mv(act, 2)                    # E
    C = snap(rd, insts)
    mv(act, 6)                    # W
    D = snap(rd, insts)

    hits = []
    for off in range(0, WIN - 8, ALIGN):
        idx = off // 4
        tA = triples_at(A1, off)
        tB = triples_at(B, off)
        tC = triples_at(C, off)
        tD = triples_at(D, off)
        common = set(tA) & set(tB) & set(tC) & set(tD)
        if not common:
            continue
        good = []
        for a in common:
            p0, p1, p2, p3 = tA[a], tB[a], tC[a], tD[a]
            dxe = p2[0] - p1[0]         # B→C 走 E
            dxw = p3[0] - p2[0]         # C→D 走 W
            if abs(dxe) < 0.25 or abs(dxw) < 0.25:
                continue
            if dxe * dxw >= 0:
                continue
            if abs(p2[1] - p1[1]) > 0.5 or abs(p2[2] - p1[2]) > 1.5:
                continue
            # 逐偏移静置判据：复位后连拍两张，这个偏移上的三元组必须一致
            v0, v1 = A0.get(a), A1.get(a)
            if v0 is None or v1 is None:
                continue
            if idx + 2 >= len(v0) or idx + 2 >= len(v1):
                continue
            if not (float(v0[idx]) == float(v1[idx])
                    and float(v0[idx + 1]) == float(v1[idx + 1])
                    and float(v0[idx + 2]) == float(v1[idx + 2])):
                continue
            good.append((a, p0, p1, p2, p3, dxe, dxw))
        if good:
            hits.append((off, good))

    print("[actor] 三向验证通过的偏移 %d 个" % len(hits))
    for off, good in hits[:20]:
        print("  +0x%03x  %d 个实例通过" % (off, len(good)))
        for a, p0, p1, p2, p3, dxe, dxw in good[:3]:
            print("      %#x  reset%s  mid%s  E%s  W%s  dxE=%.2f dxW=%.2f"
                  % (a, [round(v, 2) for v in p0], [round(v, 2) for v in p1],
                     [round(v, 2) for v in p2], [round(v, 2) for v in p3], dxe, dxw))
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    scan()


if __name__ == "__main__":
    main()
