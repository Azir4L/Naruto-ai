# -*- coding: utf-8 -*-
"""obs_spec —— 离线建集与在线采集共用的观测构建器（P1-6）。

唯一口径（dim）：
  24 = pvp_record.build24（当前 hp/orb/pos + **上一拍** CD + 由日志 t 推导的 v23）
  35 = 24 + 10 个 CD 就绪位 + 1 个替身就绪位（都取上一拍）
  43 = 35 + obs_sub 的 8 个子技能/派生维（取上一拍）

所有函数都是纯函数；跨拍状态（no_hit）通过显式 state 字典传入，不碰
pvp_record._HITST，也不读 wall clock。
"""
import numpy as np
import pvp_record as PR
import obs_contract as OC
import obs_sub as OS


def row_t(r, fallback=0.0):
    try:
        v = r.get("t")
        return float(v) if v is not None else float(fallback)
    except (TypeError, ValueError):
        return float(fallback)


def cds_to_dict(d):
    """live 存的 {slot: [left,total,ready]} -> build24 要的 {slot: {left,total,ready}}。"""
    o = {}
    for k, v in (d or {}).items():
        if isinstance(v, (list, tuple)) and len(v) == 3:
            o[k] = {"left": v[0], "total": v[1], "ready": bool(v[2])}
    return o


def S_of(r, side=0):
    """把一行 live 记录还原成 build24 需要的 S/O 字典。side 0=我方 1=对手。"""
    hp = (r.get("hpr") or [None, None])[side]
    orb = (r.get("orb") or [None, None])[side]
    pos = (r.get("pos") or [None, None])
    pos = pos[side] if side < len(pos) else None
    if pos is not None and len(pos) >= 3 and isinstance(pos, list):
        pos = tuple(pos[:3])
    else:
        pos = None
    cd = cds_to_dict(r.get("cds" if side == 0 else "cdo"))
    return {"hp_ratio": hp, "orbs": orb, "pos": pos, "cd": cd}


def _cd_ready_bits(cd):
    out = []
    for nm in OC.CD_SKILLS:
        key = OC.VARIANT_OF.get(nm, nm)
        v = (cd or {}).get(key)
        if isinstance(v, dict) and "ready" in v:
            out.append(1.0 if v["ready"] else 0.0)
        elif isinstance(v, (list, tuple)) and len(v) >= 3:
            out.append(1.0 if v[2] else 0.0)
        else:
            out.append(0.0)
    return out


def no_hit_step(row, state):
    """按日志 t 推进 no_hit 状态，返回这一拍的 v23（0..1）。"""
    t = row_t(row, state.get("_i", 0) * 0.1)
    state["_i"] = state.get("_i", 0) + 1
    ho = (row.get("hpr") or [None, None])[1]
    try:
        ho = float(ho) if ho is not None else None
    except (TypeError, ValueError):
        ho = None
    prev = state.get("prev_opp")
    if ho is not None and prev is not None and (prev - ho) > 1e-4:
        state["last_hit_t"] = t
    if ho is not None:
        state["prev_opp"] = ho
    t0 = state.get("last_hit_t")
    if t0 is None:
        return 0.0
    x = (t - t0) / 10.0
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else float(x))


def no_hit_series(rows):
    st = {}
    return [no_hit_step(r, st) for r in rows]


def _obs24_from_parts(row, prev_row, v23_now, state=None):
    s_now = S_of(row, 0)
    s_opp = S_of(row, 1)
    if prev_row is not None:
        s_now = dict(s_now)
        s_now["cd"] = cds_to_dict(prev_row.get("cds"))
    # state={} 隔离全局；v23 由传入的 v23_now 覆盖
    v, loc = PR.build24(s_now, s_opp, now=row_t(row), state={} if state is None else state)
    v[23] = float(v23_now)
    return v, loc


def obs24_at(rows, i, nh=None):
    """第 i 拍 24 维（离线）。nh 为 no_hit_series(rows) 的预计算结果。"""
    if nh is None:
        nh = no_hit_series(rows)
    return _obs24_from_parts(rows[i], rows[i - 1] if i > 0 else None, nh[i])


def obs24_row(row, prev_row=None, state=None):
    """在线单拍 24 维：state 由调用方每局新建并逐拍传入。"""
    if state is None:
        state = {}
    nh = no_hit_step(row, state)
    return _obs24_from_parts(row, prev_row, nh, state=state)


def obs_at(rows, i, dim=24, nh=None):
    """第 i 拍状态，宽度 dim ∈ {24,35,43}；CD/子技能位一律取 i-1 拍。"""
    v24, okpos = obs24_at(rows, i, nh=nh)
    if dim == 24:
        return v24, okpos
    j = i - 1 if i > 0 else i
    lag = rows[j] if 0 <= j < len(rows) else rows[i]
    lag_cd = cds_to_dict(lag.get("cds"))
    _sub = lag_cd.get("sub") or {}
    _sub_bit = 1.0 if _sub.get("ready") else 0.0
    v = np.concatenate([
        np.asarray(v24, np.float32),
        np.asarray(_cd_ready_bits(lag_cd), np.float32),
        np.asarray([_sub_bit], np.float32),
    ])
    if dim == 35:
        return v, okpos
    if dim != 43:
        raise SystemExit("dim 只能是 24 / 35 / 43，收到 %r" % (dim,))
    sub = np.asarray(OS.bits_at(rows, i), np.float32)
    return np.concatenate([v, sub]), okpos


def obs_row(row, prev_row=None, dim=43, state=None):
    """在线单拍（24/35/43），与 obs_at 同口径。"""
    if state is None:
        state = {}
    v24, okpos = obs24_row(row, prev_row=prev_row, state=state)
    if dim == 24:
        return v24, okpos
    lag = prev_row if prev_row is not None else row
    lag_cd = cds_to_dict(lag.get("cds"))
    _sub = lag_cd.get("sub") or {}
    _sub_bit = 1.0 if _sub.get("ready") else 0.0
    v = np.concatenate([
        np.asarray(v24, np.float32),
        np.asarray(_cd_ready_bits(lag_cd), np.float32),
        np.asarray([_sub_bit], np.float32),
    ])
    if dim == 35:
        return v, okpos
    if dim != 43:
        raise SystemExit("dim 只能是 24 / 35 / 43，收到 %r" % (dim,))
    sub = np.asarray(OS.bits_of_row(lag), np.float32)
    return np.concatenate([v, sub]), okpos
