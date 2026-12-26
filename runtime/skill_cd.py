# -*- coding: utf-8 -*-
"""技能冷却跟踪器（纯计算，零内存、零 UI、零重放）。

背景（DEAD_ENDS B3 已定案）：游戏内存里**没有**「剩余 CD 秒数」字段，
CD 只能由「触发时刻 + 配置 CD」算出来。本模块就是那个「算」：

    remain(slot) = max(0, cd_seconds(ninja, slot) - (now - t_trigger))

CD 真值来自 cd_table（源自游戏自带 StreamConfig/skillgroup.bytes 的 f30 字段，30 fps），
不再依赖用户口述、也不再依赖 UI 像素读数。

⚠ 输入契约：`press()` 必须由**成功释放**触发，不能由「物理按键按下」触发。
真人录像的 vkey 流记的是物理按键，同一技能相邻两次按键的最小间隔只有 1~6 帧
（冷却中照样记按键），拿它当触发时刻会把 CD 算成 0。成功释放的判据要来自
动画状态（motion.clip 切到 attack_<n>01）或回放事件，不来自按键。
"""
import time
import os, sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import cd_table

# 槽位别名 -> skillgroup 尾号。UI 顺序与 iid 顺序的对应关系见 docs/STATE.md §10。
SLOT_OF = {
    'attack': '0101',
    'skill1': '0301',
    'skill2': '0201',
    'skill3': '0401',
    'scroll': '0501',
    'summon': '0601',
    'sub':    '0901',
    'extra':  '0801',
}


class CDTracker(object):
    """按忍者的技能冷却跟踪。线程不安全（单线程轮询用）。

    t: 可注入的时钟（默认 time.monotonic），单测时传假时钟。
    """

    def __init__(self, ninja_id, t=None):
        self.ninja = str(ninja_id) if ninja_id is not None else None
        self._t = t or time.monotonic
        self.last = {}       # slot -> 触发时刻
        self.total = {}      # slot -> CD 秒（None = 无 CD）
        self._load()

    def _load(self):
        if not self.ninja:
            return
        for slot, tail in SLOT_OF.items():
            self.total[slot] = cd_table.cd_seconds(self.ninja, tail)

    # ---- 事件 ----
    def press(self, slot, now=None):
        """登记一次【成功释放】。返回本次 CD 秒数（None = 该技能无 CD）。"""
        t = self._t() if now is None else now
        self.last[slot] = t
        if slot not in self.total:
            self.total[slot] = cd_table.cd_seconds(self.ninja, SLOT_OF.get(slot, slot))
        return self.total.get(slot)

    def reset(self):
        self.last.clear()

    # ---- 查询 ----
    def remain(self, slot, now=None):
        """剩余 CD 秒数；无 CD 或已就绪返回 0.0。"""
        cd = self.total.get(slot)
        if not cd:
            return 0.0
        t0 = self.last.get(slot)
        if t0 is None:
            return 0.0
        t = self._t() if now is None else now
        return max(0.0, cd - (t - t0))

    def ready(self, slot, now=None):
        return self.remain(slot, now) <= 0.0

    def frac(self, slot, now=None):
        """就绪度 0..1（1 = 完全就绪）。给观测向量当连续特征用。"""
        cd = self.total.get(slot)
        if not cd:
            return 1.0
        return 1.0 - self.remain(slot, now) / cd

    def snapshot(self, now=None):
        """{slot: {cd, remain, ready}}，给日志/观测拼装用。"""
        t = self._t() if now is None else now
        out = {}
        for slot, cd in self.total.items():
            r = self.remain(slot, t)
            out[slot] = {'cd': cd, 'remain': round(r, 2), 'ready': r <= 0.0}
        return out

    def ready_mask(self, now=None):
        """按 nrt_actions 的动作索引给可用掩码 {slot: bool}（等同 snapshot 的 ready）。"""
        t = self._t() if now is None else now
        return {s: self.ready(s, t) for s in self.total}


def remain_of(ninja_id, slot, seconds_since_trigger):
    """无状态版本：remain = max(0, cd - 已过秒数)。给「只知道距上次多久」的调用方。"""
    cd = cd_table.cd_seconds(ninja_id, SLOT_OF.get(slot, slot))
    if not cd:
        return 0.0
    return max(0.0, cd - float(seconds_since_trigger))


def _selftest():
    global time
    fake = {'t': 100.0}
    def clock():
        return fake['t']
    tr = CDTracker('90464', t=clock)
    print('ninja 90464 total:', {k: v for k, v in tr.total.items()})
    assert abs(tr.remain('skill1') - 0.0) < 1e-9, '未触发应为 0'
    assert abs(tr.total['skill2'] - 1.0) < 1e-9, tr.total['skill2']  # 02 槽=天守御劫 30 帧=1.0s
    tr.press('skill1', now=100.0)          # skill1=03 槽 炎凰燎云破 12.0s
    fake['t'] = 105.0
    assert abs(tr.remain('skill1') - 7.0) < 1e-6, tr.remain('skill1')
    assert not tr.ready('skill1')
    fake['t'] = 112.5
    assert tr.ready('skill1') and abs(tr.remain('skill1')) < 1e-9
    tr.press('sub', now=112.5)             # 替身 15.0s
    fake['t'] = 120.0
    assert abs(tr.remain('sub') - 7.5) < 1e-6
    tr.press('scroll', now=120.0)          # 秘卷 15.0s
    fake['t'] = 130.0
    assert abs(tr.remain('scroll') - 5.0) < 1e-6
    tr.press('attack', now=130.0)          # 普攻无 CD
    assert tr.total['attack'] is None and tr.remain('attack') == 0.0
    fake['t'] = 200.0
    s = tr.snapshot()
    assert all(v['ready'] for v in s.values()), s
    assert abs(remain_of('90464', 'skill1', 3.0) - 9.0) < 1e-6
    assert remain_of('90464', 'skill1', 99.0) == 0.0
    assert abs(tr.frac('skill1', now=106.0) - (1 - 6.0 / 12.0)) < 1e-6
    print('SELFTEST OK', len(s))


if __name__ == '__main__':
    import sys as _s
    if '--selftest' in _s.argv:
        _selftest()
    elif '--ninja' in _s.argv:
        nid = _s.argv[_s.argv.index('--ninja') + 1]
        tr = CDTracker(nid)
        for k, v in sorted(tr.total.items()):
            print('%-8s %-6s cd=%s' % (k, SLOT_OF.get(k), v))
    else:
        print('usage: skill_cd.py [--selftest | --ninja NID]')