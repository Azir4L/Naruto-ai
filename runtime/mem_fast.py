"""
mem_fast.py —— 二进制快照差分：一次抓全量 float，移动前后逐位比

架构
----
设备侧只做「按 klass 枚举实例 + 把 native 结构前 512 个 float 原样写文件」，
PC 侧完全控制时序：

    dump A → 等 → dump A'  →  静止差分（必须逐位相同）
              → 注入移动 → dump B  →  移动差分

为什么必须二进制：617 实例 × 512 float 的 JSON 是 10 MB，两次要 20 MB，
adb 传输 + json.loads 都做不完 1 秒内的两次快照。二进制是 1.3 MB。

判据（缺一不可，来自实测教训）
------------------------------
1. 静止差分：|A'-A| 每一维都必须 **严格 0**（不是"很小"）。
   动画、计时器、粒子、相机插值全在这轮出局。
   实测 15446/15400 个组合能通过，说明这条筛得干净。
2. 移动差分：|B-A| 落在 [min_d, max_d]，且三维都是有限值。
3. 边界锁定：真 position 是连续 3 float（x,y,z），它的前一个（quat.w）
   和后一个（scale.x）在移动前后变化也必须很小 —— 否则同一个三元组
   会在 k-2..k 三个位置重复报出（滑动窗口伪影）。

用法
----
    py mem_fast.py --inject 2            # uinput act1 2（向东）
    py mem_fast.py --inject wasd:d      # 宿主键盘
    py mem_fast.py --bind                # 标定并写 models/pos_bind.json
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_scan as MS
import mem_truth as T
import nrt_mem as M

DEV = T.DEV
WIN = 512                                   # nrtclass 的 WIN_FLOATS
MAGIC = 0x4E525444
BIND = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "models", "pos_bind.json")


def sh(cmd, timeout=180):
    r = M.su(cmd, timeout=timeout)
    return r[1] if isinstance(r, (tuple, list)) else (r or "")


def dump_np(klass, tag="d"):
    """
    跑一次 dumpr，把文件 adb pull 回来，解析成 (nats, arr)。

    arr 形状 (n, WIN)，float32。
    """
    remote = "%s/%s.bin" % (DEV, tag)
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", ".cap", "%s.bin" % tag)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    sh("%s/nrtclass --pid %d --dumpr --klass 0x%x --out %s 2>/dev/null"
       % (DEV, M.game_pid(), klass, remote), timeout=180)
    rc, out, err = M.adb("pull", remote, local, timeout=120)
    if rc != 0 and not os.path.exists(local):
        raise RuntimeError("pull 失败 rc=%d: %s" % (rc, (err or out or "")[:300]))
    with open(local, "rb") as fp:
        blob = fp.read()
    magic, cnt = struct.unpack_from("<II", blob, 0)
    if magic != MAGIC:
        raise RuntimeError("magic 不对: 0x%x" % magic)
    rec = 8 + WIN * 4
    nats = np.empty(cnt, dtype=np.uint64)
    arr = np.empty((cnt, WIN), dtype=np.float32)
    off = 8
    for i in range(cnt):
        nats[i] = struct.unpack_from("<Q", blob, off)[0]
        arr[i] = np.frombuffer(blob, dtype=np.float32, count=WIN, offset=off + 8)
        off += rec
    return nats, arr, len(blob)


def aligned(n1, n2):
    """两次快照的实例集合可能变（对象回收），只取交集。"""
    s1 = {int(k): i for i, k in enumerate(n1)}
    s2 = {int(k): i for i, k in enumerate(n2)}
    common = sorted(set(s1) & set(s2))
    i1 = np.array([s1[k] for k in common], dtype=np.int64)
    i2 = np.array([s2[k] for k in common], dtype=np.int64)
    return np.array(common, dtype=np.uint64), i1, i2


def static_stable(nats, A, B, eps=0.0):
    """
    静止差分：逐实例、逐 float 求 |B-A|，返回 (stable_mask, delta)。
    eps=0 表示要求**逐位相同**。
    """
    common, i1, i2 = aligned(
        nats[0] if isinstance(nats, tuple) else nats,
        nats[1] if isinstance(nats, tuple) else nats)
    d = np.abs(B[i2] - A[i1])
    stable = d <= eps
    return common, i1, i2, stable, d


def find_moves(common_nats, A_al, B_al, stable_mask, min_d, max_d, edge_tol=0.5):
    """
    在「静止稳定」的位置里找移动前后位移合理的 (实例, float 偏移)。

    common_nats : 两次快照共有的实例地址（顺序与 A_al / B_al 一致）
    A_al, B_al  : 已按 common_nats 对齐的 (n, WIN) float32
    """
    delta = B_al.astype(np.float64) - A_al.astype(np.float64)
    n, W = delta.shape
    hits = []
    for r in range(n):
        row = delta[r]
        cur = B_al[r]
        for k in range(1, W - 4):
            if not (stable_mask[r, k] and stable_mask[r, k+1] and stable_mask[r, k+2]):
                continue
            dx, dy, dz = row[k], row[k+1], row[k+2]
            d = (dx*dx + dy*dy + dz*dz) ** 0.5
            if d < min_d or d > max_d:
                continue
            if abs(row[k-1]) > edge_tol:          # 前一个 float（quat.w）应稳定
                continue
            if abs(row[k+3]) > edge_tol:          # 后一个 float（scale.x）应稳定
                continue
            if np.any(np.abs(cur[k:k+3]) > 20000):
                continue
            hits.append((float(d), int(common_nats[r]), k,
                         float(cur[k]), float(cur[k+1]), float(cur[k+2])))
    hits.sort(key=lambda h: -h[0])
    return hits


def inject(spec, hold_ms):
    if spec.startswith("wasd:"):
        MS.key_hold(spec.split(":")[1], hold_ms)
    else:
        d = int(spec)
        sh("%s/nrtctl \"act1 %d\"" % (DEV, d))
        time.sleep(hold_ms / 1000.0)
        sh("%s/nrtctl release" % DEV)
    time.sleep(0.6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--klass", default="")
    ap.add_argument("--inject", default="2")
    ap.add_argument("--hold", type=int, default=1500)
    ap.add_argument("--min-d", type=float, default=1.0)
    ap.add_argument("--max-d", type=float, default=40.0)
    ap.add_argument("--idle", type=float, default=1.2)
    ap.add_argument("--bind", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()

    klass = int(args.klass, 16) if args.klass else MS.pick_klass()
    if not klass:
        print("建类表失败")
        return 1
    print("klass=0x%x" % klass)

    print("[1] dump A")
    nA, A, szA = dump_np(klass, "mA")
    print("    %d 实例 / %.2f MB" % (len(nA), szA / 1048576.0))
    time.sleep(args.idle)

    print("[2] dump A'（静止对照）")
    nA2, A2, _ = dump_np(klass, "mA2")

    print("[3] 静止差分…")
    common, i1, i2 = aligned(nA, nA2)
    dstat = np.abs(A2[i2] - A[i1])
    stable_mask = dstat == 0.0
    print("    %d 实例对齐，稳定 (实例,float) 组合 %d / %d"
          % (len(common), int(stable_mask.sum()), stable_mask.size))
    Aal = A[i1]

    print("[4] 注入 %s，按住 %dms" % (args.inject, args.hold))
    inject(args.inject, args.hold)

    print("[5] dump B")
    nB, B, _ = dump_np(klass, "mB")

    print("[6] 移动差分…")
    commonB, j1, j2 = aligned(nA, nB)
    # 只保留同时在 A' 对照里稳定、且在 B 里也存在的实例
    posA = {int(k): i for i, k in enumerate(common)}
    sel = [(i, posA[int(k)]) for i, k in enumerate(commonB) if int(k) in posA]
    if not sel:
        print("    没有共同实例")
        return 1
    ib = np.array([x[0] for x in sel], dtype=np.int64)
    ia = np.array([x[1] for x in sel], dtype=np.int64)
    A_al = Aal[ia]
    B_al = B[j2[ib]]
    st_al = stable_mask[ia]
    com_al = commonB[ib]
    hits = find_moves(com_al, A_al, B_al, st_al, args.min_d, args.max_d)
    print("    候选 %d 条（对齐实例 %d）" % (len(hits), len(com_al)))
    for d, nat, k, x, y, z in hits[:args.top]:
        print("      nat=0x%x off=%d  pos=(%.3f, %.3f, %.3f)  d=%.3f"
              % (nat, k, x, y, z, d))

    if hits and args.bind:
        d, nat, k, x, y, z = hits[0]
        os.makedirs(os.path.dirname(BIND), exist_ok=True)
        with open(BIND, "w", encoding="utf-8") as fp:
            json.dump(dict(pid=M.game_pid(), klass="0x%x" % klass,
                           nat="0x%x" % nat, float_offset=k,
                           pos_addr="0x%x" % (nat + k * 4),
                           pos=[x, y, z], d=d, ts=time.time()),
                      fp, indent=2)
        print("[7] 绑定写入 %s" % os.path.normpath(BIND))
    return 0


if __name__ == "__main__":
    sys.exit(main())
