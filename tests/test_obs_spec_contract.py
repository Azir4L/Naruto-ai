# -*- coding: utf-8 -*-
"""obs 契约与统一构建器的基础断言：dim 长度、常量关系、v23 与 wall clock 无关、非法 dim 明确报错。"""
import os, sys
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
import obs_spec as OBS
import obs_contract as OC
import obs_sub as OS


def _row(i, t=0.0):
    return {
        "i": i, "t": t,
        "hpr": [1.0, 1.0], "orb": [2, 2],
        "pos": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]],
        "cds": {"skill2": [0, 30, 1], "sub2": [0, 0, 1], "sub": [300, 450, 0], "attack": [0, 0, 1]},
        "cdo": {"skill2": [0, 30, 1], "sub2": [0, 0, 1]},
    }


def test_contract_constants():
    assert OC.STATE_DIM == 24
    assert OC.EXT_DIM == 34
    assert OC.EXT_DIM_SUB_READY == 35
    assert OS.EXT_DIM_SUB == 43
    assert not hasattr(OC, "EXT_DIM_SUB")


def test_dims_and_errors():
    rows = [_row(0, 0.0), _row(1, 0.1), _row(2, 0.2)]
    for d in (24, 35, 43):
        a, _ = OBS.obs_at(rows, 1, dim=d)
        b, _ = OBS.obs_row(rows[1], rows[0], dim=d, state={})
        assert a.shape == (d,)
        assert np.allclose(a, b, equal_nan=True)
    for bad in (0, 34, 36, 44, 100):
        try:
            OBS.obs_at(rows, 1, dim=bad)
        except (Exception, SystemExit):
            pass
        else:
            raise AssertionError("dim=%r should fail" % (bad,))


def test_v23_state_only():
    rows = [_row(0, 100.0), _row(1, 100.1), _row(2, 100.2)]
    nh = OBS.no_hit_series(rows)
    a, _ = OBS.obs_at(rows, 2, dim=24, nh=nh)
    b, _ = OBS.obs_at(rows, 2, dim=24, nh=nh)
    assert a.shape == (24,) and np.allclose(a, b, equal_nan=True)
    # 两拍未命中 => 未命中时长按相对时间累计，不依赖当前 wall clock
    st = {}
    OBS.obs_row(rows[0], None, dim=24, state=st)
    OBS.obs_row(rows[1], rows[0], dim=24, state=st)
    v, _ = OBS.obs_row(rows[2], rows[1], dim=24, state=st)
    assert abs(float(v[23]) - float(a[23])) < 1e-6


if __name__ == "__main__":
    test_contract_constants()
    test_dims_and_errors()
    test_v23_state_only()
    print("OK test_obs_spec_contract")
