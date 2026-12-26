# -*- coding: utf-8 -*-
"""实战（PVP）链路「假活」校验 —— 一拍到底是不是真数据。

★ 2026-12-13 14:17 实测定型（naruto-ai/docs/STATE.md §42.8）。

背景：退局/掉线之后 pm **不一定读 0**。实测出现过一整段「看起来还在跑」的假数据：

    坐标   pos = [31329.77, 31329.77, 0.0]      两侧同值，无物理意义
    CD     self 只剩 2 个键 scroll/summon        SkillModel 链断了
    hp     self hp = 0（hp=[0, 3105960]）        但 actor 仍非 0
    aid    冻结 7
    frame  冻结 0

这套数据混进训练集 = 整段标签对齐到静止画面，比缺数据更糟。三道校验取「与业务无关的
物理/结构不变量」，比 hp==0 可靠（某些模式 hp 本来就可能 0）。

用法：

    import live_valid as LV
    ok, why = LV.check(snap)                 # snap = env._live / live_fast.frame()
    ok, why = LV.check(snap, pms_self=..., pms_opp=...)

判据（任一命中即无效）：
    L1  frame == 0 或缺失            → 'clk-frozen'
    L2  任一 pos 的 |x| > POS_MAX 或非有限数 → 'pos-out-of-world'
    L3  self 的 CD 槽数 < CD_MIN     → 'cd-chain-broken'
    L4  （可选）pm 过期：给了 pms 时 pm 必须与快照里的 pm 一致
"""

from __future__ import annotations

import math

POS_MAX = 30.0      # 世界场地半宽约 ±10，30 是远超任何真实坐标的宽松上限
CD_MIN = 5          # 正常 8~9 槽（attack/scroll/skill1/skill2/skill3/sub/sub2/summon/ult）
CLK_MIN = 1         # frame < 1 视为时钟没跑

_NAMES = ('clk-frozen', 'pos-out-of-world', 'cd-chain-broken', 'pm-stale')


def _finite(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return not (math.isnan(f) or math.isinf(f))


def pos_ok(p):
    """单个位置三元组是否在物理世界内。"""
    if not p or len(p) < 2:
        return False
    if not _finite(p[0]) or not _finite(p[1]):
        return False
    return abs(float(p[0])) <= POS_MAX


def _side_cd(side):
    """兼容两套结构：live_fast.frame() 的 ['cd'][slot] 与 cd_live.read() 的 [slot]。"""
    if not side:
        return {}
    cd = side.get('cd')
    if isinstance(cd, dict) and cd:
        return cd
    # cd_live 口径：slot 直接挂在这一层
    out = {}
    for k, v in side.items():
        if isinstance(v, dict) and ('total' in v or 'left' in v or 'ready' in v):
            out[k] = v
    return out


def check(snap, pms_self=0, pms_opp=0, need_pos=True, need_cd=True):
    """返回 (ok, why)。why 为 None 表示这一拍可用。

    snap: live_fast.Fast.frame() 的返回值，或 env._live。
    need_pos/need_cd: 某些模式（大厅/练习场准备页）没有 CD 也不必判。
    """
    if not snap:
        return False, 'no-snapshot'

    f = snap.get('frame')
    try:
        fi = int(f or 0)
    except (TypeError, ValueError):
        fi = 0
    if fi < CLK_MIN:
        return False, 'clk-frozen'

    s = snap.get('self') or {}
    o = snap.get('opp') or {}

    if pms_self:
        got = int(s.get('pm') or 0)
        if got and got != int(pms_self):
            return False, 'pm-stale'
    if pms_opp:
        got = int(o.get('pm') or 0)
        if got and got != int(pms_opp):
            return False, 'pm-stale'

    if need_pos:
        if not pos_ok(s.get('pos')):
            return False, 'pos-out-of-world'
        if o and not pos_ok(o.get('pos')):
            return False, 'pos-out-of-world'

    if need_cd:
        n = len(_side_cd(s))
        if n < CD_MIN:
            return False, 'cd-chain-broken'

    return True, None


def describe(snap):
    """一行诊断串，给采集日志用。"""
    s = snap.get('self') or {}
    o = snap.get('opp') or {}
    return ('frame=%s pos_s=%s pos_o=%s cd_s=%d cd_o=%d'
            % (snap.get('frame'), s.get('pos'), o.get('pos'),
               len(_side_cd(s)), len(_side_cd(o))))

def from_rec(rec):
    """把 .tmp/_pvp_rec9.jsonl 那种扁平录制行折成 check() 认的快照结构。

    录制行字段：t/i/frame/pos=[[s],[o]]/hp=[s,o_max]/aid=[s,o]/atk/cdL_s/cdL_o/ok24..ok82
    cdL_s / cdL_o 是 {slot: 剩余帧 or 0} 的字典。
    """
    if not isinstance(rec, dict):
        return {}
    if isinstance(rec.get('self'), dict):
        return rec                      # 已经是快照结构
    pos = rec.get('pos') or [None, None]
    cd_s = rec.get('cdL_s') or {}
    cd_o = rec.get('cdL_o') or {}
    return {
        'frame': rec.get('frame'),
        'self': {'pos': pos[0] if len(pos) > 0 else None,
                 'cd': {k: {'left': v, 'ready': (v or 0) <= 0} for k, v in cd_s.items()}},
        'opp': {'pos': pos[1] if len(pos) > 1 else None,
                'cd': {k: {'left': v, 'ready': (v or 0) <= 0} for k, v in cd_o.items()}},
    }
