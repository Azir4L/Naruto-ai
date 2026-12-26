# -*- coding: utf-8 -*-
"""obs_summon.py - 通灵槽(aid=41)技能ID读取与效果特征（永不抛异常）。

通灵槽与秘卷槽共用 SkillModel 字典，PlayerModel+0x338 -> Dictionary<aid, SkillModel>，
SkillModel+0x1c = 该槽实际装配招式 skillID（与 obs_scroll 同位置）。
官方表 models/summon_buffs.json 58 条，skill_id 形如 920010101；取前5位做家族键。
实测对局里 aid=41 读到的 skillID 可能是 9 位非 920xx 家族（如 905010601/991770643），
查不到时使用全表中位数先验并在 feat 标记 prior=True；身份本身由 item_identity 词表记住。
输出每侧 6 维：cd / dmg / ctrl / buff / def / dot。
"""
import json, os, struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OFF_PATH = os.path.join(ROOT, 'models', 'summon_buffs.json')
FALLBACK_PATH = os.path.join(ROOT, 'models', 'summon_shape.json')
CACHE_PATH = os.path.join(ROOT, 'models', 'summon_live.json')

P_SKILLS = 0x338
AID_SUMMON = 41
SM_ID = 0x1c
FAM_LEN = 5
SUMMON_DIM = 12
SUMMON_NAMES = ('s_summon_cd', 's_summon_dmg', 's_summon_ctrl', 's_summon_buff', 's_summon_def', 's_summon_dot',
                'o_summon_cd', 'o_summon_dmg', 'o_summon_ctrl', 'o_summon_buff', 'o_summon_def', 'o_summon_dot')

DMG_WORDS = ('伤害', '造成', '撞击', '爆炸', '攻击')
CTRL_WORDS = ('浮空', '击飞', '击退', '抓取', '束缚', '眩晕', '定身', '吸附', '减速', '禁止', '封印', '击倒')
BUFF_WORDS = ('提升', '增加', '恢复', '回复', '强化', '增益', '护盾', '治疗')
DEF_WORDS = ('无敌', '霸体', '护盾', '保护', '减伤', '防御', '免疫')
DOT_WORDS = ('持续', '毒', '灼烧', '延迟', '每秒')

OFF = {}
try:
    with open(OFF_PATH, encoding='utf-8') as _f:
        _L = json.load(_f)
except Exception:
    _L = []
if not _L:
    try:
        with open(FALLBACK_PATH, encoding='utf-8') as _f:
            _L = json.load(_f)
    except Exception:
        _L = []
for _x in _L:
    sid = str(_x.get('skill_id') or '')
    if len(sid) < FAM_LEN and _x.get('id'):
        sid = str(_x.get('id')) + '0101'
    if len(sid) < FAM_LEN:
        continue
    desc = ' '.join(str(_x.get(k) or '') for k in ('desc1', 'desc2', 'desc'))
    try:
        cd = float(_x.get('cd') or 20.0)
    except Exception:
        cd = 20.0
    OFF[sid[:FAM_LEN]] = {
        'name': str(_x.get('name') or '').strip(),
        'id': str(_x.get('id') or ''), 'skill_id': sid, 'cd': cd,
        'dmg': 1.0 if any(w in desc for w in DMG_WORDS) else 0.0,
        'ctrl': 1.0 if any(w in desc for w in CTRL_WORDS) else 0.0,
        'buff': 1.0 if any(w in desc for w in BUFF_WORDS) else 0.0,
        'def': 1.0 if any(w in desc for w in DEF_WORDS) else 0.0,
        'dot': 1.0 if any(w in desc for w in DOT_WORDS) else 0.0,
        'desc': desc[:200],
    }

def _prior():
    rows = list(OFF.values()) or [{'cd': 20.0, 'dmg': 0.0, 'ctrl': 0.0, 'buff': 0.0, 'def': 0.0, 'dot': 0.0}]
    def med(k):
        s = sorted(float(v.get(k) or 0.0) for v in rows)
        return s[len(s) // 2]
    return {'name': '?', 'id': '?', 'cd': med('cd'), 'dmg': med('dmg'), 'ctrl': med('ctrl'),
            'buff': med('buff'), 'def': med('def'), 'dot': med('dot'), 'prior': True}

PRIOR = _prior()
_SID = {}
_LAST = (None, None)

def _q8(rd, addr):
    if not addr or addr < 0x1000:
        return 0
    lo, hi = rd.read_i32([addr, addr + 4])
    return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)

def _dict_get(rd, dic, key, cap=64):
    if not dic:
        return 0
    ents = _q8(rd, dic + 0x18)
    if not ents:
        return 0
    raw = rd.block_bin(ents + 0x20, cap * 0x18)
    for i in range(cap):
        o = i * 0x18
        h = struct.unpack('<i', raw[o + 8:o + 12])[0]
        v = struct.unpack('<Q', raw[o + 0x10:o + 0x18])[0]
        if v == 0:
            break
        if h == key:
            return v
    return 0

def read_sid(rd, pm):
    if not pm or pm < 0x1000:
        return 0
    try:
        dic = _q8(rd, pm + P_SKILLS)
        sm = _dict_get(rd, dic, AID_SUMMON)
        if not sm:
            return 0
        return int(rd.read_i32([sm + SM_ID])[0])
    except Exception:
        return 0

def feat_of(sid, prior=True):
    zero = {'cd': 0.0, 'dmg': 0.0, 'ctrl': 0.0, 'buff': 0.0, 'def': 0.0, 'dot': 0.0, 'name': '', 'id': '', 'prior': True}
    if not sid:
        return PRIOR if prior else zero
    try:
        fam = str(int(sid))[:FAM_LEN]
    except Exception:
        fam = str(sid)[:FAM_LEN]
    v = OFF.get(fam)
    if v:
        return v
    return PRIOR if prior else zero

def _side(sid):
    f = feat_of(sid)
    return [min(1.0, float(f.get('cd') or 0.0) / 40.0), float(f.get('dmg') or 0.0),
            float(f.get('ctrl') or 0.0), float(f.get('buff') or 0.0),
            float(f.get('def') or 0.0), float(f.get('dot') or 0.0)], f

def warm(rd, pms, verbose=False, force=False):
    global _LAST
    got = [0, 0]
    for i, nm in enumerate(('self', 'opp')):
        pm = int((pms or {}).get(nm) or 0)
        if not pm:
            continue
        sid = _SID.get(pm)
        if force and pm in _SID:
            _SID.pop(pm, None)
            sid = None
        if not sid:
            sid = read_sid(rd, pm)
            if sid:
                _SID[pm] = sid
        got[i] = int(sid or 0)
    if got[0] or got[1]:
        _LAST = tuple(got)
    if verbose:
        print('[obs_summon] sid self=%s(%s) opp=%s(%s)' % (got[0], feat_of(got[0]).get('name'), got[1], feat_of(got[1]).get('name')))
    return tuple(got)

def reset():
    global _LAST
    _SID.clear()
    _LAST = (None, None)

def read(rd=None, pms=None, verbose=False):
    try:
        if rd is None:
            import live_read as LR
            c = LR.reader(); rd = c.rd
        if not pms:
            pms = {'self': 0, 'opp': 0}
        sids = warm(rd, pms, verbose=verbose)
        vs, fs = _side(sids[0]); vo, fo = _side(sids[1])
        return {'ok': True, 'v': vs + vo, 'sid': sids, 'feat': (fs, fo)}
    except Exception as e:
        vs, fs = _side(0); vo, fo = _side(0)
        return {'ok': False, 'v': vs + vo, 'why': ['obs_summon: %s' % e], 'sid': _LAST, 'feat': (fs, fo)}