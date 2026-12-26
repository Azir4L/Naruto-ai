# -*- coding: utf-8 -*-
"""action_history.py —— 动作历史 + 对手资源/状态 + 受击/保护代理观测块（离线建集/在线推理共用）。

56 维基础块（ACTION_DIM_V2）：
  0..9   上一拍我方原始 aid 的动作类型
  10..19 上一拍对手原始 aid 的动作类型
  20..29 当前拍对手原始 aid 的动作类型
  30..47 对手 cdo 9 个技能的 left/total 比例与 ready 位
  48..53 对手当前 atk/cm/dead、上一拍我方 atk/cm/dead、双方动作连续拍数
再接 18 维系受击/保护/锁定/墙角代理（STATE_DIM=18）：
  0..7   双方当前掉血、受伤标记、受伤记忆、2.5s 累计伤害
  8..9   双方保护等级代理（按累计伤害粗分 0..3）
  10..13 我方 canmove/dead、双方 locked_not_hurt（硬体/出招锁定代理）
  14..17 双方离墙比例、墙角标记
只使用上一拍/对手信息，不使用当拍我方 aid，避免把预测标签 A[i] 泄漏进观测。
"""
import numpy as np

ACTION_DIM_V1 = 30
FLOW_DIM = 26
ACTION_DIM_V2 = ACTION_DIM_V1 + FLOW_DIM   # 56
HPR_DROP = 0.002
HURT_WIN = 2.5
U_MIN, U_MAX = -7.74, 7.74
STATE_DIM = 18
ACTION_DIM_V3 = ACTION_DIM_V2 + STATE_DIM # 74
SELF_CD_DIM = 9
ACTION_DIM_V4 = ACTION_DIM_V3 + SELF_CD_DIM  # 83
OWN_CD_OFFSET = ACTION_DIM_V3
KIN_DIM = 16
KIN_OFFSET = ACTION_DIM_V4
ACTION_DIM_V5 = ACTION_DIM_V4 + KIN_DIM  # 99
SEQ_DIM = 38
SEQ_OFFSET = ACTION_DIM_V5
REC_DECAY = 1.5
REC_WIN = 4.0
ACTION_DIM_SEQ = ACTION_DIM_V5 + SEQ_DIM  # 137 (实验块，未达显著，默认不启用)
TEMP_DIM = 20
TEMP_OFFSET = ACTION_DIM_V5
ACTION_DIM_V6 = ACTION_DIM_V5 + TEMP_DIM  # 119
ACTION_DIM = ACTION_DIM_V5  # 99 生产默认（阶段/冷却变化 119 维实验未过 2σ）
# ★ 2026-12-17 17:3x 硬观测块（ACTION_DIM_HARD=107）：dead i32 的字节语义实测后新增。
#   P_DEAD=0x379 起始 i32 跨 0x379..0x37c：低字节=真死亡，byte3(0x37c)=对手受击/硬直标志。
#   旧 _flow_flag('dead') 把 16777216 也当 1.0，为兼容已训练 99 维模型保持旧口径不动；
#   正确语义放进独立 8 维硬块，由 --hard-obs 显式启用（A/B 候选）。
HARD_DIM = 8
HARD_OFFSET = ACTION_DIM_V5
ACTION_DIM_HARD = ACTION_DIM_V5 + HARD_DIM  # 107


def _raw_pair(row, key):
    a = (row or {}).get(key)
    if isinstance(a, (list, tuple)):
        return [int(x or 0) for x in a[:2]] + [0] * max(0, 2 - len(a))
    return [0, 0]


def _hard_vec(row, prev_row):
    """8 维硬观测：只做整数位提取，不进任何事后结算量（决策时刻可得）。"""
    out = np.zeros(HARD_DIM, dtype=np.float32)
    d = _raw_pair(row, 'dead')
    p = _raw_pair(prev_row, 'dead') if prev_row is not None else [0, 0]
    ob = (d[1] >> 24) & 0xff          # 对手 0x37c 字节
    out[0] = 1.0 if (ob & 0x01) else 0.0   # bit24 受击/硬直主位
    out[1] = 1.0 if (ob & 0x02) else 0.0   # bit25
    out[2] = 1.0 if (ob & 0x10) else 0.0   # bit28
    out[3] = 1.0 if (d[1] & 0xff) else 0.0 # 对手真死亡低字节
    out[4] = 1.0 if ((p[1] >> 24) & 0x01) else 0.0  # 上一拍对手受击位
    out[5] = 1.0 if (d[0] & 0xff) else 0.0 # 我方真死亡低字节
    out[6] = 1.0 if ((d[0] >> 24) & 0xff) else 0.0  # 我方 byte3（实测全 0，留对称位）
    out[7] = 1.0 if (p[1] & 0xff) else 0.0 # 上一拍对手真死亡低字节
    return out
CD_DELTA_KEYS = ('attack','skill1','skill2','skill3','ult','scroll','summon','sub')
OPP_CD_KEYS = ('attack', 'skill1', 'skill2', 'skill3', 'ult', 'scroll', 'summon', 'sub', 'sub2')
RUN_CAP = 10
N_CLASS = 10
# aid -> 动作类型：0 其它/移动/静止，1 普攻，2 一技能，3 二技能，4 三技能，
# 5 奥义，6 替身，7 通灵，8 秘卷，9 子技能
AID_CLS = {4: 1, 38: 2, 37: 3, 45: 4, 39: 5, 46: 6, 41: 7, 40: 8, 47: 9}


def cls_of(aid):
    try:
        return AID_CLS.get(int(aid), 0)
    except Exception:
        return 0


def pair_of(row):
    a = (row or {}).get('aid')
    if isinstance(a, (list, tuple)):
        s = a[0] if len(a) > 0 else 0
        o = a[1] if len(a) > 1 else 0
    else:
        s, o = a, 0
    return s, o


def feature(prev_self_aid, prev_opp_aid, cur_opp_aid):
    v = np.zeros(ACTION_DIM_V1, dtype=np.float32)
    v[cls_of(prev_self_aid)] = 1.0
    v[N_CLASS + cls_of(prev_opp_aid)] = 1.0
    v[2 * N_CLASS + cls_of(cur_opp_aid)] = 1.0
    return v


def _flow_flag(row, key, side):
    a = (row or {}).get(key)
    if isinstance(a, (list, tuple)) and side < len(a):
        return 1.0 if a[side] else 0.0
    return 0.0


def _flow_cd(row):
    out = np.zeros(18, dtype=np.float32)
    cd = (row or {}).get('cdo') or {}
    for i, k in enumerate(OPP_CD_KEYS):
        v = cd.get(k)
        left = total = 0.0
        ready = 0.0
        if isinstance(v, (list, tuple)) and len(v) >= 3:
            try:
                left = float(v[0] or 0)
                total = float(v[1] or 0)
                ready = 1.0 if v[2] else 0.0
            except (TypeError, ValueError):
                pass
        if total > 0:
            out[i] = max(0.0, min(1.0, left / total))
        out[9 + i] = ready
    return out


def _run_len(rows, i, side):
    if i < 0 or i >= len(rows):
        return 0
    rd = rows[i].get('rd')
    aid = pair_of(rows[i])[side]
    n = 1
    j = i - 1
    while j >= 0 and n < RUN_CAP and rows[j].get('rd') == rd and pair_of(rows[j])[side] == aid:
        n += 1
        j -= 1
    return n


def _flow_vec(row, prev_row, self_prev_run, opp_run):
    out = np.zeros(FLOW_DIM, dtype=np.float32)
    out[:18] = _flow_cd(row)
    out[18] = _flow_flag(row, 'atk', 1)
    out[19] = _flow_flag(row, 'cm', 1)
    out[20] = _flow_flag(row, 'dead', 1)
    if prev_row is not None:
        out[21] = _flow_flag(prev_row, 'atk', 0)
        out[22] = _flow_flag(prev_row, 'cm', 0)
        out[23] = _flow_flag(prev_row, 'dead', 0)
    out[24] = min(1.0, float(self_prev_run) / float(RUN_CAP))
    out[25] = min(1.0, float(opp_run) / float(RUN_CAP))
    return out


def _self_cd_vec(row):
    out = np.zeros(SELF_CD_DIM, dtype=np.float32)
    cd = (row or {}).get('cds') or {}
    for i, k in enumerate(OPP_CD_KEYS):
        v = cd.get(k)
        left = total = 0.0
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            try:
                left = float(v[0] or 0); total = float(v[1] or 0)
            except (TypeError, ValueError):
                pass
        if total > 0:
            out[i] = max(0.0, min(1.0, left / total))
    return out


def _kin_vec(row, prev_row, dt):
    out = np.zeros(KIN_DIM, dtype=np.float32)
    if prev_row is None or dt <= 1e-4:
        return out
    try:
        p0 = prev_row.get('pos'); p1 = row.get('pos')
        if not isinstance(p0, (list, tuple)) or not isinstance(p1, (list, tuple)) or len(p0) < 2 or len(p1) < 2:
            return out
        sq2 = 1.4142135623730951
        def gvel(a, b):
            du = (float(b[0][0]) - float(a[0][0])) / dt / 10.0
            dv = ((float(b[0][2]) - float(a[0][2])) * sq2) / dt / 10.0
            dh = (((float(b[0][1]) - float(b[0][2])) - (float(a[0][1]) - float(a[0][2]))) / sq2) / dt / 10.0
            return du, dv, dh
        def gpos(p):
            x = float(p[0][0]); z = float(p[0][2]); y = float(p[0][1])
            h = (y - z) / sq2
            return x, z * sq2, h
        su, sv, sh = gvel(p0, p1)
        ou = (float(p1[1][0]) - float(p0[1][0])) / dt / 10.0
        ov = ((float(p1[1][2]) - float(p0[1][2])) * sq2) / dt / 10.0
        oh = (((float(p1[1][1]) - float(p1[1][2])) - (float(p0[1][1]) - float(p0[1][2]))) / sq2) / dt / 10.0
        clamp = lambda v: float(max(-2.5, min(2.5, v)))
        su = clamp(su); sv = clamp(sv); sh = clamp(sh); ou = clamp(ou); ov = clamp(ov); oh = clamp(oh)
        ss = clamp((su * su + sv * sv) ** 0.5); os = clamp((ou * ou + ov * ov) ** 0.5)
        s0u, s0v, s0h = float(p0[0][0]), float(p0[0][2]) * sq2, (float(p0[0][1]) - float(p0[0][2])) / sq2
        s1u, s1v, s1h = float(p1[0][0]), float(p1[0][2]) * sq2, (float(p1[0][1]) - float(p1[0][2])) / sq2
        o0u, o0v, o0h = float(p0[1][0]), float(p0[1][2]) * sq2, (float(p0[1][1]) - float(p0[1][2])) / sq2
        o1u, o1v, o1h = float(p1[1][0]), float(p1[1][2]) * sq2, (float(p1[1][1]) - float(p1[1][2])) / sq2
        dx = o1u - s1u; dv = o1v - s1v; dn = (dx * dx + dv * dv) ** 0.5
        diru, dirv = (dx / dn, dv / dn) if dn > 1e-6 else (0.0, 1.0)
        dist0 = ((o0u - s0u) ** 2 + (o0v - s0v) ** 2) ** 0.5
        dist1 = ((o1u - s1u) ** 2 + (o1v - s1v) ** 2) ** 0.5
        relu = clamp((o1u - o0u - (s1u - s0u)) / dt / 10.0)
        relv = clamp((o1v - o0v - (s1v - s0v)) / dt / 10.0)
        closing = clamp(-(relu * diru + relv * dirv))
        out[:] = [su, sv, sh, ss, ou, ov, oh, os, relu, relv, closing,
                  clamp(s1h / 5.0), clamp(o1h / 5.0),
                  clamp((su * diru + sv * dirv)), clamp((ou * diru + ov * dirv)),
                  clamp((dist1 - dist0) / dt / 10.0)]
    except Exception:
        return np.zeros(KIN_DIM, dtype=np.float32)
    return out


def _mini(row):
    return {'rd': (row or {}).get('rd'), 't': (row or {}).get('t'), 'aid': list(pair_of(row))}


def _seq_vec(rows, i):
    out = np.zeros(SEQ_DIM, dtype=np.float32)
    if i < 0 or i >= len(rows):
        return out
    row = rows[i]; rd = row.get('rd'); t = _row_t(row, i)
    if i > 0 and rows[i - 1].get('rd') == rd:
        p_s, p_o = pair_of(rows[i - 1])
        j = i - 1
        while j >= 0 and rows[j].get('rd') == rd and pair_of(rows[j])[0] == p_s:
            j -= 1
        if j >= 0 and rows[j].get('rd') == rd:
            out[cls_of(pair_of(rows[j])[0])] = 1.0
        else:
            out[0] = 1.0
        _, cur_o = pair_of(rows[i])
        j = i - 1
        while j >= 0 and rows[j].get('rd') == rd and pair_of(rows[j])[1] == cur_o:
            j -= 1
        if j >= 0 and rows[j].get('rd') == rd:
            out[10 + cls_of(pair_of(rows[j])[1])] = 1.0
        else:
            out[10] = 1.0
    else:
        out[0] = 1.0; out[10] = 1.0
    for side, start, base in ((0, i - 1, 20), (1, i, 29)):
        seen = set()
        j = start
        while j >= 0 and rows[j].get('rd') == rd:
            dt = t - _row_t(rows[j], j)
            if dt > REC_WIN + 1e-6 or dt < -1e-6:
                if dt < -1e-6:
                    j -= 1; continue
                break
            cls = cls_of(pair_of(rows[j])[side])
            if cls > 0 and cls not in seen:
                out[base + cls - 1] = float(np.exp(-max(0.0, dt) / REC_DECAY))
                seen.add(cls)
                if len(seen) >= 9:
                    break
            j -= 1
    return out


def _seq_online(row, prev_row, mem):
    rd = row.get('rd')
    if mem.get('seq_rd') != rd:
        mem['seq_rd'] = rd; mem['seq_hist'] = []
    hist = mem.get('seq_hist')
    if not isinstance(hist, list):
        hist = []; mem['seq_hist'] = hist
    if prev_row is not None and prev_row.get('rd') == rd:
        pr = _mini(prev_row)
        if not hist or hist[-1].get('t') != pr['t'] or hist[-1].get('aid') != pr['aid']:
            hist.append(pr)
    cur = _mini(row)
    rows = hist + [cur]
    v = _seq_vec(rows, len(rows) - 1)
    hist.append(cur)
    if len(hist) > 6000:
        del hist[:-6000]
    mem['seq_hist'] = hist
    return v


def _hpr(row, side):
    a = (row or {}).get('hpr')
    if isinstance(a, (list, tuple)) and side < len(a):
        try:
            v = float(a[side])
            if v == v:
                return max(0.0, min(1.0, v))
        except (TypeError, ValueError):
            pass
    hp = (row or {}).get('hp')
    hm = (row or {}).get('hmax')
    if isinstance(hp, (list, tuple)) and isinstance(hm, (list, tuple)) and side < len(hp) and side < len(hm):
        try:
            h = float(hm[side] or 0); c = float(hp[side] or 0)
            if h > 0 and 0 <= c <= h:
                return c / h
        except (TypeError, ValueError):
            pass
    return None


def _row_t(row, i=0):
    try:
        return float((row or {}).get('t', i))
    except (TypeError, ValueError):
        return float(i)


def _combat_from_events(row, events):
    out = np.zeros(STATE_DIM, dtype=np.float32)
    t = _row_t(row)
    for side in (0, 1):
        ev = [e for e in (events.get(side) or []) if t - e[0] <= HURT_WIN + 1e-6]
        drop = 0.0
        for e in ev:
            if abs(e[0] - t) <= 0.26:
                drop += e[1]
        dsum = sum(e[1] for e in ev)
        age = (t - max(e[0] for e in ev)) if ev else None
        hurt_mem = float(np.exp(-age / 0.5)) if age is not None and age <= HURT_WIN else 0.0
        out[side * 4 + 0] = min(1.0, drop)
        out[side * 4 + 1] = 1.0 if drop > 0 else 0.0
        out[side * 4 + 2] = hurt_mem
        out[side * 4 + 3] = min(1.0, dsum / 0.25)
        lv = 0.0 if dsum < 0.03 else (1.0 if dsum < 0.10 else (2.0 if dsum < 0.20 else 3.0))
        out[8 + side] = lv / 3.0
    cm = (row or {}).get('cm') or [1, 1]
    dead = (row or {}).get('dead') or [0, 0]
    try:
        s_cm = 1.0 if cm[0] else 0.0; s_dead = 1.0 if dead[0] else 0.0
        o_cm = 1.0 if cm[1] else 0.0
    except Exception:
        s_cm = o_cm = 1.0; s_dead = 0.0
    out[10] = s_cm; out[11] = s_dead
    out[12] = (1.0 - s_cm) * (1.0 if out[2] < 0.2 else 0.0)
    out[13] = (1.0 - o_cm) * (1.0 if out[6] < 0.2 else 0.0)
    pos = (row or {}).get('pos')
    for side in (0, 1):
        w = 0.0; corner = 0.0
        try:
            u = float(pos[side][0]) if isinstance(pos, (list, tuple)) and len(pos) > side else 0.0
            u = max(U_MIN, min(U_MAX, u))
            w = min(abs(u - U_MIN), abs(U_MAX - u)) / ((U_MAX - U_MIN) * 0.5)
            corner = 1.0 if w < 0.18 else 0.0
        except Exception:
            pass
        out[14 + side] = float(max(0.0, min(1.0, w)))
        out[16 + side] = corner
    return out


def _combat_vec_offline(rows, i):
    row = rows[i]; rd = row.get('rd'); t = _row_t(row, i)
    events = {0: [], 1: []}
    j = i
    while j >= 1 and i - j < 50:
        if rows[j].get('rd') != rd:
            break
        if rows[j - 1].get('rd') == rd:
            tj = _row_t(rows[j], j)
            if t - tj <= HURT_WIN + 0.1:
                for side in (0, 1):
                    p = _hpr(rows[j - 1], side); c = _hpr(rows[j], side)
                    if p is not None and c is not None and (p - c) > HPR_DROP:
                        events[side].append((tj, p - c))
        j -= 1
    return _combat_from_events(row, events)


def from_rows(rows, i, dim=None):
    """离线建集：第 i 行的观测块；只用 i-1 行（同回合）和 i 行对手。dim=ACTION_DIM_HARD 时追加 8 维硬块。"""
    prev_s, prev_o = 0, 0
    if i > 0 and rows[i - 1].get('rd') == rows[i].get('rd'):
        prev_s, prev_o = pair_of(rows[i - 1])
    _, cur_o = pair_of(rows[i])
    hard = dim == ACTION_DIM_HARD
    v = np.zeros(ACTION_DIM_HARD if hard else ACTION_DIM, dtype=np.float32)
    v[:ACTION_DIM_V1] = feature(prev_s, prev_o, cur_o)
    same = i > 0 and rows[i - 1].get('rd') == rows[i].get('rd')
    prev_row = rows[i - 1] if same else None
    self_prev_run = _run_len(rows, i - 1, 0) if same else 0
    opp_run = _run_len(rows, i, 1)
    v[ACTION_DIM_V1:ACTION_DIM_V2] = _flow_vec(rows[i], prev_row, self_prev_run, opp_run)
    v[ACTION_DIM_V2:OWN_CD_OFFSET] = _combat_vec_offline(rows, i)
    v[OWN_CD_OFFSET:KIN_OFFSET] = _self_cd_vec(rows[i])
    same_kin = i > 0 and rows[i - 1].get('rd') == rows[i].get('rd')
    dt = (_row_t(rows[i], i) - _row_t(rows[i - 1], i - 1)) if same_kin else 0.0
    v[KIN_OFFSET:SEQ_OFFSET] = _kin_vec(rows[i], rows[i - 1] if same_kin else None, dt)
    if hard:
        v[HARD_OFFSET:ACTION_DIM_HARD] = _hard_vec(rows[i], rows[i - 1] if same_kin else None)
    return v


def from_row(row, prev_row):
    """在线推理：用上一拍行 prev_row 与当前行 row 生成同一口径的特征。"""
    prev_s, prev_o = 0, 0
    if prev_row is not None and prev_row.get('rd') == row.get('rd'):
        prev_s, prev_o = pair_of(prev_row)
    _, cur_o = pair_of(row)
    return feature(prev_s, prev_o, cur_o)


def from_row_full(row, prev_row, mem=None, dim=None):
    """在线推理：30 动作历史 + 26 对手资源/状态 + 18 受击/保护/锁定代理；dim=56 兼容旧模型。"""
    if mem is None:
        mem = {}
    same = prev_row is not None and prev_row.get('rd') == row.get('rd')
    prev_s, prev_o = pair_of(prev_row) if same else (0, 0)
    cur_s, cur_o = pair_of(row)
    hard = dim == ACTION_DIM_HARD
    v = np.zeros(ACTION_DIM_HARD if hard else ACTION_DIM, dtype=np.float32)
    v[:ACTION_DIM_V1] = feature(prev_s, prev_o, cur_o)
    self_prev_run = int(mem.get('self_run') or 0) if same else 0
    if same and mem.get('rd') == row.get('rd') and cur_o == mem.get('opp_aid'):
        opp_run = int(mem.get('opp_run') or 0) + 1
    else:
        opp_run = 1
    opp_run = min(RUN_CAP, opp_run)
    v[ACTION_DIM_V1:ACTION_DIM_V2] = _flow_vec(row, prev_row if same else None, self_prev_run, opp_run)
    cb = mem.get('combat')
    if not isinstance(cb, dict):
        cb = {'rd': None, 'events': {0: [], 1: []}}
        mem['combat'] = cb
    if cb.get('rd') != row.get('rd'):
        cb['rd'] = row.get('rd')
        cb['events'] = {0: [], 1: []}
    evs = cb['events']; t = _row_t(row)
    if same:
        for side in (0, 1):
            p = _hpr(prev_row, side); c = _hpr(row, side)
            if p is not None and c is not None and (p - c) > HPR_DROP:
                evs.setdefault(side, []).append((t, p - c))
    for side in (0, 1):
        evs[side] = [e for e in (evs.get(side) or []) if t - e[0] <= HURT_WIN + 0.1]
    v[ACTION_DIM_V2:OWN_CD_OFFSET] = _combat_from_events(row, evs)
    v[OWN_CD_OFFSET:KIN_OFFSET] = _self_cd_vec(row)
    dt = (_row_t(row) - _row_t(prev_row)) if same else 0.0
    v[KIN_OFFSET:SEQ_OFFSET] = _kin_vec(row, prev_row if same else None, dt)
    if hard:
        v[HARD_OFFSET:ACTION_DIM_HARD] = _hard_vec(row, prev_row if same else None)
    if same and mem.get('rd') == row.get('rd') and cur_s == mem.get('self_aid'):
        self_run = int(mem.get('self_run') or 0) + 1
    else:
        self_run = 1
    mem['rd'] = row.get('rd')
    mem['self_aid'] = cur_s
    mem['self_run'] = min(RUN_CAP, self_run)
    mem['opp_aid'] = cur_o
    mem['opp_run'] = opp_run
    if dim == ACTION_DIM_V2:
        return v[:ACTION_DIM_V2]
    if dim == ACTION_DIM_V3:
        return v[:ACTION_DIM_V3]
    if dim == ACTION_DIM_V4:
        return v[:ACTION_DIM_V4]
    if dim == ACTION_DIM_V5:
        return v[:ACTION_DIM_V5]
    if dim == ACTION_DIM_HARD:
        return v[:ACTION_DIM_HARD]
    return v[:ACTION_DIM]


def _aid(row, side):
    try:
        a = row.get('aid') if isinstance(row, dict) else None
        return int(a[side]) if a is not None and len(a) > side else 0
    except Exception:
        return 0


def _aid_run(rows, j, side):
    if j < 0 or j >= len(rows):
        return 0
    rd = rows[j].get('rd'); a = _aid(rows[j], side); n = 1; k = j - 1
    while k >= 0 and rows[k].get('rd') == rd and _aid(rows[k], side) == a and n < 50:
        n += 1; k -= 1
    return n


def _cd_map(row, side):
    if not isinstance(row, dict):
        return {}
    return (row.get('cds') if side == 0 else row.get('cdo')) or {}


def _cd_delta(r0, r1, side):
    out = np.zeros(len(CD_DELTA_KEYS), dtype=np.float32)
    if not r0 or not r1:
        return out
    d0 = _cd_map(r0, side); d1 = _cd_map(r1, side)
    for k, key in enumerate(CD_DELTA_KEYS):
        a = d0.get(key); b = d1.get(key)
        if not isinstance(a, (list, tuple)) or not isinstance(b, (list, tuple)) or len(a) < 1 or len(b) < 1:
            continue
        try:
            l0 = float(a[0]); l1 = float(b[0])
            tot = float(b[1]) if len(b) > 1 and b[1] else (float(a[1]) if len(a) > 1 else 0.0)
            if tot <= 0:
                continue
            out[k] = float(np.clip((l0 - l1) / tot, -1.5, 1.5))
        except Exception:
            pass
    return out


def _phase_vec_offline(rows, i):
    out = np.zeros(TEMP_DIM, dtype=np.float32)
    if i <= 0:
        return out
    prev = rows[i - 1]
    if prev.get('rd') != rows[i].get('rd'):
        return out
    prev2 = rows[i - 2] if i >= 2 and rows[i - 2].get('rd') == rows[i].get('rd') else None
    out[0] = min(RUN_CAP, _aid_run(rows, i - 1, 0)) / float(RUN_CAP)
    out[1] = 1.0 if prev2 is not None and _aid(prev, 0) != _aid(prev2, 0) else 0.0
    out[2] = min(RUN_CAP, _aid_run(rows, i, 1)) / float(RUN_CAP)
    out[3] = 1.0 if _aid(rows[i], 1) != _aid(prev, 1) else 0.0
    if prev2 is not None:
        out[4:12] = _cd_delta(prev2, prev, 0)
    out[12:20] = _cd_delta(prev, rows[i], 1)
    return out


def _phase_vec_online(row, prev_row, prev2, mem, opp_run):
    out = np.zeros(TEMP_DIM, dtype=np.float32)
    if prev_row is None or prev_row.get('rd') != row.get('rd'):
        return out
    out[0] = min(RUN_CAP, int(mem.get('self_run') or 0)) / float(RUN_CAP)
    out[1] = 1.0 if prev2 is not None and _aid(prev_row, 0) != _aid(prev2, 0) else 0.0
    out[2] = min(RUN_CAP, int(opp_run or 0)) / float(RUN_CAP)
    out[3] = 1.0 if _aid(row, 1) != _aid(prev_row, 1) else 0.0
    if prev2 is not None:
        out[4:12] = _cd_delta(prev2, prev_row, 0)
    out[12:20] = _cd_delta(prev_row, row, 1)
    return out
