# -*- coding: utf-8 -*-
"""2026-12-19 CD 槽 inn 重绑跟随：sm+off -> sp -> inn 每帧重走，key 每帧现读。"""
import os, sys, struct
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, 'runtime'))
import live_fast as LF


class FakeRd:
    """按字节寻址的假内存：dict[address] -> byte；read_i32 读 4 字节小端有符号。"""
    def __init__(self):
        self.mem = {}

    def w32(self, addr, v):
        self.mem[addr] = struct.pack('<i', v)

    def wmask(self, addr, v):
        v = v & 0xFFFFFFFF
        if v >= 0x80000000:
            v -= 0x100000000
        self.mem[addr] = struct.pack('<i', v)

    def read_i32(self, addrs):
        out = []
        for a in addrs:
            if a not in self.mem:
                if (a - 4) in self.mem:
                    out.append(0)        # 真实内存里未写的高 32 位读作 0
                    continue
                raise RuntimeError('DdReader: %#x 取不到' % a)
            out.append(struct.unpack('<i', self.mem[a])[0])
        return out

    def read_i32_partial(self, addrs):
        return [struct.unpack('<i', self.mem[a])[0] if a in self.mem else None
                for a in addrs]


SM = 0x2000000          # SkillModel 基址（假）
INN1 = 0x1000000        # 旧 inner
INN2 = 0x1400000        # 重绑后的新 inner
ARR1 = 0x1800000        # 旧数组
ARR2 = 0x1c00000        # 新数组


def build_fake():
    """构造一个最小内存：self/opp 的 pm/clock/tf/ai + self 的一个 CD 槽（three slots d/last/cd）。"""
    rd = FakeRd()
    # self side: actor 0x3000000 -> pm 0x3100000 / tf 0x3200000 / clk 0x3300000
    rd.wmask(0x3000000 + LF.A_MODEL, 0x3100000)
    rd.wmask(0x3000000 + LF.A_TF, 0x3200000)
    rd.wmask(0x3000000 + LF.A_CLOCK, 0x3300000)
    rd.w32(0x3300000 + LF.CLK_FRAME, 100)
    rd.w32(0x3100000 + LF.P_AID, 4)
    rd.w32(0x3100000 + LF.P_PREV, 0)
    rd.w32(0x3100000 + LF.P_ATK, 0)
    rd.w32(0x3100000 + LF.P_CANMOVE, 1)
    rd.w32(0x3100000 + LF.P_DEAD, 0)
    rd.w32(0x3100000 + LF.P_RESTYPE, 0)
    rd.wmask(0x3100000 + LF.ATTR_INFO, 0x3400000)
    rd.w32(0x3400000 + LF.A_MP, 50)
    rd.w32(0x3400000 + LF.A_MAXMP, 100)
    rd.w32(0x3400000 + LF.A_MAXHP, 1000)
    rd.w32(0x3400000 + LF.A_MAXHP + 4, 0)
    for i in range(9):
        rd.w32(0x3200000 + LF.TF_SLOTS + i * 16, 0)
        rd.w32(0x3200000 + LF.TF_SLOTS + i * 16 + 4, 0)
    # 一个 CD 槽：SkillModel sm 的 d/last/cd 槽地址指向 sp（+0x10=inn）
    for off in (0x198, 0x1c0, 0x1c8):
        sp = 0x3500000 + (off - 0x198)
        rd.wmask(SM + off, sp)
        rd.wmask(sp + 0x10, INN1)
    return rd


def make_fast(rd):
    f = LF.Fast.__new__(LF.Fast)
    f.pid = 1234; f.verbose = False; f.cd = None; f.rd = rd; f.frames_ok = 0
    f.built_at = 0.0
    f.frames_bad = 0; f.frames_soft = 0; f.last_ms = 0.0
    f.cd_inn_rebind = 0; f.cd_key_chg = 0; f.cd_last_rebind = 0.0
    T = {'cd': [], 'hp_tbl': {}}
    for nm in ('self', 'opp'):
        T[nm] = {'actor': 0x3000000 if nm == 'self' else 0, 'pm': 0x3100000,
                 'tf': 0x3200000, 'clk': 0x3300000, 'ai': 0x3400000,
                 'hp_slot': 0, 'hp_inner': 0, 'orb_slot': 0, 'orb_inn': 0,
                 'orbmax_slot': 0, 'orbmax_inn': 0}
    T['cd'].append({'nm': 'self', 'slot': 'skill1', 'k': 'cd', 'inn': INN1,
                    'key': 0, 'sm_addr': SM + 0x1c8})
    f.T = T
    return f


def seed_inner(rd, inn, arr, key, idx, value):
    rd.wmask(inn + 0x10, arr & 0xFFFFFFFF)
    rd.wmask(inn + 0x14, arr >> 32)
    rd.w32(inn + 0x18, 0)
    rd.wmask(inn + 0x18, key)
    rd.w32(inn + 0x1c, idx)
    rd.wmask(arr + 0x20 + idx * 4, value ^ (key & 0xFFFFFFFF))


def test_rebind_followed():
    rd = build_fake()
    seed_inner(rd, INN1, ARR1, 0x1111, 1, 600)
    f = make_fast(rd)
    f.T['self']['pm'] = 0
    # 第一帧：inn=INN1，值 600
    out = f.frame(with_cd=True)
    assert f.cd_inn_rebind == 0, f.cd_inn_rebind
    assert out['self']['cd']['skill1']['total'] == 600, out['self']['cd'].get('skill1')
    # 游戏把 sp+0x10 重绑到 INN2（新 key=0x2222, arr=ARR2, idx=2, value=450）
    rd.wmask(0x3500000 + 0x30 + 0x10, INN2)   # 'cd' 槽的 sp = 0x3500030（+0x10 是 inn）
    seed_inner(rd, INN2, ARR2, 0x2222, 2, 450)
    out = f.frame(with_cd=True)
    assert f.cd_inn_rebind == 1, f.cd_inn_rebind
    assert f.T['cd'][0]['inn'] == INN2
    assert out['self']['cd']['skill1']['total'] == 450, out['self']['cd'].get('skill1')
    assert f.cd_key_chg >= 1
    print('PASS test_rebind_followed')


def test_key_change_without_rebind():
    rd = build_fake()
    seed_inner(rd, INN1, ARR1, 0x1111, 1, 600)
    f = make_fast(rd)
    f.frame(with_cd=True)
    assert f.T['cd'][0]['key'] == 0x1111
    # inn 不变，但 key 被换（同一数组里重写 key 与密文）
    rd.wmask(INN1 + 0x18, 0x3333)
    rd.wmask(ARR1 + 0x20 + 1 * 4, 500 ^ 0x3333)
    out = f.frame(with_cd=True)
    assert f.T['cd'][0]['inn'] == INN1
    assert f.T['cd'][0]['key'] == 0x3333
    assert out['self']['cd']['skill1']['total'] == 500, out['self']['cd'].get('skill1')
    print('PASS test_key_change_without_rebind')


if __name__ == '__main__':
    test_rebind_followed()
    test_key_change_without_rebind()
    print('PASS test_cd_inn_refresh')
