# -*- coding: utf-8 -*-
"""pos_opp16 —— 用**结构签名**（TRS 4x4 矩阵 + 0x50 后副本）全网扫，不再靠值启发式。

起因（实 dump `0x76e676ee9b90` ±0x200 得到）：
    我方位置记录的完整布局是「转置线性变换 + 平移行」：
        +0x1d0  [ -1.25   0      0     0 ]     row0  (m00 m01 m02 m03)
        +0x1e0  [  0      1.25   0     0 ]     row1
        +0x1f0  [  0      0      1     0 ]     row2
        +0x200  [ pos.x   pos.y  pos.z  1 ]     row3  ← POS 就是这一行的前 3 个 float
        +0x210  [  1      0      0     0 ]     单位 3x3（另一个矩阵）
        +0x220  [  0      1      0     0 ]
        +0x230  [  0      0      1     0 ]
        +0x240  [ bx      by     bz     1 ]     另一个点
        +0x250  [ pos.x   pos.y  pos.z  0 ]     ★ 位置副本，w=0，正好 +0x50
所以「真位置」的**结构签名**是（i = pos 的 float 下标）：
  1) s[i+3] == 1.0
  2) s[i+20]，s[i+21]，s[i+22] == s[i]，s[i+1]，s[i+2]    且 s[i+23] == 0.0
  3) 3x3（i-12..i-1）是等比缩放的旋转：三行两两正交、行长接近、|det|>1e-6
这套判据**完全不看数值大小**，所以对「木桩 / 浮空 / 不动的敌人」同样有效。
"""
import glob
import os
import sys

import numpy as np

NPZ_DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "models", "opp_walk.npz")
SQ2 = 1.41421356


def find_matrix_pos(arr):
    """在 float32 数组里找所有满足结构签名的 pos 下标。"""
    s = arr.astype(np.float64)
    n = s.size
    if n < 32:
        return np.zeros(0, dtype=np.int64)
    i = np.arange(12, n - 24)
    ok = s[i + 3] == 1.0
    ok &= s[i + 20] == s[i]
    ok &= s[i + 21] == s[i + 1]
    ok &= s[i + 22] == s[i + 2]
    ok &= s[i + 23] == 0.0
    # 3x3 行向量（每行 4 个 float，第 4 个是 m03）
    r0 = np.stack([s[i - 12], s[i - 11], s[i - 10]], 1)
    r1 = np.stack([s[i - 8], s[i - 7], s[i - 6]], 1)
    r2 = np.stack([s[i - 4], s[i - 3], s[i - 2]], 1)
    fin = np.isfinite(r0).all(1) & np.isfinite(r1).all(1) & np.isfinite(r2).all(1)
    ok &= fin
    n0 = np.linalg.norm(r0, axis=1)
    n1 = np.linalg.norm(r1, axis=1)
    n2 = np.linalg.norm(r2, axis=1)
    ok &= (n0 > 1e-4) & (n1 > 1e-4) & (n2 > 1e-4)
    ok &= (n0 < 1e3) & (n1 < 1e3) & (n2 < 1e3)
    dot = (np.abs((r0 * r1).sum(1)) < 1e-3 * n0 * n1) & \
          (np.abs((r0 * r2).sum(1)) < 1e-3 * n0 * n2) & \
          (np.abs((r1 * r2).sum(1)) < 1e-3 * n1 * n2)
    ok &= dot
    # 等比：三行长度的最大/最小比 < 2
    mx = np.maximum(np.maximum(n0, n1), n2)
    mn = np.minimum(np.minimum(n0, n1), n2)
    with np.errstate(divide="ignore", invalid="ignore"):
        ok &= (mx / np.maximum(mn, 1e-9)) < 2.0
    ok &= mn > 1e-4
    # 位置有限
    ok &= np.isfinite(s[i]) & np.isfinite(s[i + 1]) & np.isfinite(s[i + 2])
    return np.nonzero(ok)[0]


def verify_self(path=None):
    """先在已知我方地址上验证签名成立（自检）。"""
    import json
    import nrtread
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "models", "pos_field.json")
    with open(p, "r", encoding="utf-8") as f:
        d = json.load(f)
    S = int(d.get("self_cur") or d.get("self_t"), 16)
    rd = nrtread.open_reader()
    lo = S - 0x100
    b = rd.block_bin(lo, 0x300)
    f = np.frombuffer(b, dtype=np.float32)
    idx = find_matrix_pos(f)
    hit = [lo + int(k) * 4 for k in idx]
    print("[self-check] 我方 0x%x 附近 0x300 字节内命中 %d 个矩阵位置：%s"
          % (S, len(hit), ["0x%x" % h for h in hit]))
    print("[self-check] 我方地址本身是否命中：%s" % (S in hit))
    return S in hit


def analyze(npz, limit=40):
    d = np.load(npz)
    n = int(d["nseg"][0])
    sA = d["selfA"].astype(np.float64) if "selfA" in d else d["sA"].astype(np.float64)
    sB = d["selfB"].astype(np.float64) if "selfB" in d else d["sB"].astype(np.float64)
    print("[opp16] %s  selfA=%s selfB=%s 漂移 %.3f"
          % (os.path.basename(npz), np.round(sA, 3), np.round(sB, 3),
             float(np.linalg.norm(sB - sA))))
    rows = []
    for k in range(n):
        lo = int(d["lo_%d" % k][0])
        A = d["A_%d" % k]
        B = d["B_%d" % k]
        ia = find_matrix_pos(A)
        ib = find_matrix_pos(B)
        if ia.size == 0 and ib.size == 0:
            continue
        print("  段%d 矩阵位置 A=%d B=%d" % (k, ia.size, ib.size))
        common = np.intersect1d(ia, ib)
        for j in common:
            j = int(j)
            pa = A[j:j + 3].astype(np.float64)
            pb = B[j:j + 3].astype(np.float64)
            rows.append((lo + j * 4, pa, pb, float(np.linalg.norm(pb - pa)),
                         float(np.linalg.norm(pa - sA)), float(np.linalg.norm(pb - sB))))
    print("\n[opp16] 两拍都在的矩阵位置 %d 个" % len(rows))
    rows.sort(key=lambda r: r[4])
    for a, pa, pb, mv, ga, gb in rows[:limit]:
        hA = (pa[1] - pa[2]) / SQ2
        hB = (pb[1] - pb[2]) / SQ2
        print("  0x%x A=%s B=%s 移%.2f 距我A=%.2f B=%.2f h%+.2f->%+.2f"
              % (a, np.round(pa, 3), np.round(pb, 3), mv, ga, gb, hA, hB))
    return rows


def main():
    ap = sys.argv[1:]
    if not ap or ap[0] == "self":
        verify_self()
        return
    files = ap if ap[0] != "-" else [NPZ_DEFAULT]
    for f in files:
        if os.path.exists(f):
            analyze(f)


if __name__ == "__main__":
    main()
