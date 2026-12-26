# -*- coding: utf-8 -*-
"""2026-12-19 新版忍者 CD 毒值钳制：judge/_judge 合法值不变，超限值回落/判就绪。"""
import os, sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
import live_fast as LF
import cd_live as CL


def test_poison_values_become_ready_zero():
    for fn in (LF.judge, CL._judge):
        for bad in (26230, 92022, 1333763222, 7462, 20250, 1801):
            r = fn(bad, 0, bad, 1000)
            assert r['total'] == 0 and r['left'] == 0 and r['ready'] is True, (fn.__name__, bad, r)
            assert r['why'] == 'poison', (fn.__name__, bad, r)


def test_normal_values_unchanged():
    for fn in (LF.judge, CL._judge):
        # 刚用：total=600, 当前帧 100, 上次用 100 -> left=600
        r = fn(600, 100, 600, 100)
        assert r['total'] == 600 and r['left'] == 600 and r['ready'] is False, (fn.__name__, r)
        # 递减中：上次用 0, 当前帧 100 -> left=500
        r = fn(600, 0, 600, 100)
        assert r['total'] == 600 and r['left'] == 500 and r['ready'] is False, (fn.__name__, r)
        # 从未使用
        r = fn(600, -600, 600, 100)
        assert r['total'] == 600 and r['ready'] is True and r['why'] == 'never-used', (fn.__name__, r)
        # 无 CD
        r = fn(0, 0, 0, 100)
        assert r['total'] == 0 and r['ready'] is True and r['why'] == 'no-cd', (fn.__name__, r)
        # cd 被毒但 d 合法 -> 回落 d
        r = fn(26230, 0, 600, 100)
        assert r['total'] == 600 and r['left'] == 500, (fn.__name__, r)
        # 合法上界内的最大值 1380 应被保留（scroll）
        r = fn(1380, -1380, 1380, 100)
        assert r['total'] == 1380 and r['why'] == 'never-used', (fn.__name__, r)


if __name__ == '__main__':
    test_poison_values_become_ready_zero()
    test_normal_values_unchanged()
    print('PASS test_cd_poison_clamp')
