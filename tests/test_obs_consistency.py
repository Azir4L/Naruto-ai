# -*- coding: utf-8 -*-
"""P1-6 黄金测试：离线 obs_at 与在线 obs_row 逐位一致、v23 不依赖 wall clock。"""
import os, sys, json
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
import obs_spec as OBS
import obs_contract as OC
import obs_sub as OS


def _row(i, t, hp_opp, left, ready, pos_s=(0.0, 0.0, 0.0), pos_o=(1.0, 0.0, 0.0)):
    return {
        "i": i, "t": t,
        "hpr": [1.0, hp_opp], "orb": [2, 2],
        "pos": [list(pos_s), list(pos_o)],
        "cds": {"skill2": [left, 30, 1 if ready else 0],
                "sub2": [0, 0, 1], "sub": [300, 450, 0],
                "attack": [0, 0, 1]},
        "cdo": {"skill2": [0, 30, 1], "sub2": [0, 0, 1]},
    }


def test_synthetic():
    rows = [
        _row(0, 0.0, 1.0, 0, True),
        _row(1, 0.1, 0.9, 10, False),
        _row(2, 0.2, 0.9, 5, False),
        _row(3, 0.3, 0.9, 0, True),
    ]
    nh = OBS.no_hit_series(rows)
    assert abs(nh[0] - 0.0) < 1e-9 and abs(nh[1] - 0.0) < 1e-9
    assert abs(nh[2] - 0.01) < 1e-9 and abs(nh[3] - 0.02) < 1e-9
    st = {}
    prev = None
    for i, r in enumerate(rows):
        for d in (24, 35, 43):
            a, _ = OBS.obs_at(rows, i, dim=d, nh=nh)
            b, _ = OBS.obs_row(r, prev, dim=d, state=st)
            assert a.shape[0] == d
            assert np.allclose(a, b, equal_nan=True, atol=1e-6), (i, d, a, b)
        prev = r
    v1, _ = OBS.obs_at(rows, 1, dim=35, nh=nh)
    v2, _ = OBS.obs_at(rows, 2, dim=35, nh=nh)
    k = OC.CD_SKILLS.index("skill2")
    assert v1[24 + k] == 1.0 and v2[24 + k] == 0.0
    a1 = np.stack([OBS.obs_at(rows, i, 43, nh=nh)[0] for i in range(len(rows))])
    a2 = np.stack([OBS.obs_at(rows, i, 43, nh=nh)[0] for i in range(len(rows))])
    assert np.allclose(a1, a2, equal_nan=True)
    assert OC.EXT_DIM == 34 and OC.EXT_DIM_SUB_READY == 35 and OS.EXT_DIM_SUB == 43
    assert not hasattr(OC, "EXT_DIM_SUB")


def test_real_recording_if_present():
    p = os.path.join(_ROOT, ".cap", "live", "live-20261214-201333.jsonl")
    if not os.path.exists(p):
        return
    rows = []
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if "aid" in r:
            rows.append(r)
    if not rows:
        return
    nh = OBS.no_hit_series(rows)
    st = {}
    prev = None
    for i, r in enumerate(rows):
        for d in (24, 35, 43):
            a, _ = OBS.obs_at(rows, i, dim=d, nh=nh)
            b, _ = OBS.obs_row(r, prev, dim=d, state=st)
            assert np.allclose(a, b, equal_nan=True, atol=1e-6), (i, d)
        prev = r


if __name__ == "__main__":
    test_synthetic()
    test_real_recording_if_present()
    print("OK test_obs_consistency")