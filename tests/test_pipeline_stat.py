# -*- coding: utf-8 -*-
"""P0-1/P0-2 统计与验证集身份的最小回归：指纹排除 v23、配对 bootstrap 判据方向正确且确定。"""
import os, sys
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
import pipeline as P


def test_fingerprint_excludes_v23_and_reads_identity():
    S = np.arange(8 * 24, dtype=np.float32).reshape(8, 24)
    A = np.arange(8, dtype=np.int64) % 5
    G = np.array(["g%d" % i for i in range(8)])
    va = np.array([0, 2, 4, 6])
    f0 = P.val_fingerprint(S, A, G, va)
    S2 = S.copy(); S2[:, 23] += 7.0
    assert P.val_fingerprint(S2, A, G, va) == f0
    S3 = S.copy(); S3[2, 0] += 1.0
    assert P.val_fingerprint(S3, A, G, va) != f0
    A2 = A.copy(); A2[4] = 99
    assert P.val_fingerprint(S, A2, G, va) != f0
    G2 = G.copy(); G2[6] = "changed"
    assert P.val_fingerprint(S, A, G2, va) != f0


def test_paired_bootstrap_direction_and_zero_noise():
    y = np.array([0] * 20 + [1] * 20, dtype=np.int64)
    a = np.stack([np.zeros_like(y) for _ in range(3)])
    b = np.stack([y.copy() for _ in range(3)])
    obs, se, lo, hi = P.paired_bootstrap(a, b, y, n_boot=300, seed=123)
    assert abs(obs - 0.5) < 1e-9
    assert se == 0.0 and lo == hi == 0.5
    obs2, se2, lo2, hi2 = P.paired_bootstrap(b, a, y, n_boot=300, seed=123)
    assert abs(obs2 + 0.5) < 1e-9 and se2 == 0.0 and lo2 == hi2 == -0.5
    # 同 seed 可复现；不同 seed 不改变观测差
    a2, s1, _, _ = P.paired_bootstrap(a, b, y, n_boot=300, seed=7)
    b2, s2, _, _ = P.paired_bootstrap(a, b, y, n_boot=300, seed=7)
    assert a2 == b2 and s1 == s2
    assert abs(a2 - 0.5) < 1e-9


if __name__ == "__main__":
    test_fingerprint_excludes_v23_and_reads_identity()
    test_paired_bootstrap_direction_and_zero_noise()
    print("OK test_pipeline_stat")
