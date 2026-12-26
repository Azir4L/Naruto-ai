# -*- coding: utf-8 -*-
"""pos_opp18 —— 在**我方坐标同一记录数组**里找敌方 TRS 矩阵。

动机（为什么这版和前面 17 版都不同）：
  前面所有版本都在「全进程盲扫」或「按值猜」，而 2026-11-05 实 dump 证明
  我方坐标是一段 **stride 0x30 的 TRS 4x4 记录数组**：
      0x76e676ee9b60  ← 前一条记录的平移行
      0x76e676ee9b90  ← 我方位移行（本条记录）
  同一场景里敌方 Fighter 由同一套系统创建，它的矩阵极可能落在**同一条数组**上，
  也就是我方 ±几十 KB 之内。前面从没在「我方附近」用结构签名扫过
  （只在 ±0x200 用数值差分扫过，且只扫到包围盒）。

方法：
  1. 读我方 WINDOW 字节（默认 256 KB），两拍（静置 / 召唤后）
  2. 用 pos_opp16.find_matrix_pos 在**两拍**里都找矩阵位置
  3. 交集 -> 候选；逐候选看召唤前后位移
  4. 同时打印「只有召唤后才变成矩阵」的位置（对象池新建的迹象）

用法：
  py pos_opp18.py                # 默认窗口 256 KB
  py pos_opp18.py --win 65536
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import htable
import nrtread
import panel as P
import pos_rebuild as PR
import relaunch as R
from pos_opp16 import find_matrix_pos

SELF = 0x76e676ee9b90
# 已知的「召唤落点缓存」：x 跟着我方走。它变了才说明召唤真的生效。
WITNESS = (0x76e677e9b1e0, 0x76e677e9cff0, 0x76e677e9c810)


def readwin(rd, base, n):
    """把 [base-n, base+n] 读成 float32 数组。整块读失败时退化成 256KB 分块。"""
    lo = (base - n) & ~0x3
    size = 2 * n
    buf = bytearray()
    step = 256 * 1024
    off = 0
    while off < size:
        nb = min(step, size - off)
        try:
            b = rd.block_bin(lo + off, nb)
        except Exception:
            b = b"\x00" * nb
        buf += b
        off += nb
    a = np.frombuffer(bytes(buf), dtype=np.float32).astype(np.float64)
    del buf
    return lo, a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--win", type=int, default=131072)
    ap.add_argument("--tries", type=int, default=3)
    a = ap.parse_args()

    rd = nrtread.open_reader()
    print("[opp18] pid=%s 窗口 ±%d KB" % (rd.pid(), a.win // 1024))
    act = PR.act_client()

    R.tap(1024, 88, wait=1.8)
    time.sleep(1.0)
    P.set_switch(P.SW_ENEMY_ATK, False)

    def w3(addr):
        return np.array(rd.read_f32([addr, addr + 4, addr + 8]), dtype=np.float32)

    w0 = [w3(c) for c in WITNESS]
    hp0 = htable.read_pair()
    print("[opp18] 证人(前) %s   hp %.3f/%.3f" %
          ([list(np.round(x, 2)) for x in w0], hp0[0], hp0[1]))

    lo, A = readwin(rd, SELF, a.win)
    print("[opp18] 读入 %.1f MB  基址 0x%x" % (A.size * 4 / 1e6, lo))
    mA = find_matrix_pos(A)
    print("[opp18] 静置拍矩阵位置 %d 个" % mA.size)
    if mA.size:
        print("        距我方位移行最近的几个: %s" %
              [hex(lo + int(i) * 4) for i in mA[np.argsort(np.abs(mA * 4 - (SELF - lo)))[:12]]])

    summon_ok = False
    B = None
    for t in range(a.tries):
        P.summon_enemy()
        time.sleep(1.3)
        w1 = [w3(c) for c in WITNESS]
        moved = max(float(np.linalg.norm(w1[i] - w0[i])) for i in range(len(WITNESS)))
        print("[opp18] 召唤 try%d 证人 %s 位移 %.2f" %
              (t + 1, [list(np.round(x, 2)) for x in w1], moved))
        hp1 = htable.read_pair()
        print("[opp18]          hp %.3f -> %.3f" % (hp0[1], hp1[1]))
        _, B = readwin(rd, SELF, a.win)
        if moved > 0.3:
            summon_ok = True
            break
    if not summon_ok:
        print("!! 证人始终没动：召唤没有生效，本轮数据不可用于「排除」结论")

    mB = find_matrix_pos(B)
    print("[opp18] 召唤拍矩阵位置 %d 个" % mB.size)
    common = np.intersect1d(mA, mB)
    print("[opp18] 两拍共存 %d 个" % common.size)

    if common.size:
        ci = np.asarray(common, dtype=np.int64).reshape(-1)
        # A[ci] 是标量（ci 是 float 下标），必须自己拼出 3 列
        pa = np.stack([A[ci], A[ci + 1], A[ci + 2]], axis=1)
        pb = np.stack([B[ci], B[ci + 1], B[ci + 2]], axis=1)
        mv = np.linalg.norm(pb - pa, axis=1)
        fin = np.isfinite(mv)
        order = np.argsort(-np.where(fin, mv, -1))
        print("[opp18] 召唤前后位移排序（前 20）：")
        for j in order[:20]:
            if not fin[j]:
                continue
            i = int(ci[j])
            print("   0x%x  %s -> %s   移%.2f" %
                  (lo + i * 4, np.round(pa[j], 3), np.round(pb[j], 3), mv[j]))
        big = int((fin & (mv > 0.5)).sum())
        print("[opp18] 位移 >0.5 的：%d 个" % big)
    else:
        print("[opp18] 两拍没有共存矩阵 -> 换更大窗口或换段")


if __name__ == "__main__":
    main()
