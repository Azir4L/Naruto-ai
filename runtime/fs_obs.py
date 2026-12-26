# -*- coding: utf-8 -*-
"""fs_obs.py —— 用官方 `FighterState`（51 字段）构造观测向量。

为什么另起一套，而不是改 `obs_contract.py`
------------------------------------------
`obs_contract.STATE_DIM=24 / EXT_DIM=34 / EXT_DIM_SUB_READY=35` 是**自测**出来的
观测（血量靠 `hp_side.json` 的内存地址、CD 靠事件估值、坐标靠撞墙法）。
那套契约的每一维都有历史包袱：已经训了 `bc_atk_34.pt`、`bc_sub_obs35.pt`、
sweep 单调性证据全部挂在它上面，动它就是作废已有一切。

而官方 `FighterState` 是**直接读出来的真值**（`libLocalAIService.so` 的
`.rodata` 内嵌 FileDescriptorProto → `models/nn/state_schema.json`）：
    hp / mp / skill{1,2,3}_cd / substitute_cd / item_skill_cd / psy_skill_cd
    distance_from_{left,right,top,bottom}   ← 官方坐标，不用再测
    be_hit_boxes / hit_boxes                 ← 判定框（两个对角八分体）
    protection_level / stun_frame / can_be_* / is_liedown / hold_flag
    cur_skill{actionID, cur_frame, frame_stage, attackType, ...}
    available_frame_input / skill{1,2,3}_skill_left / hit_combo_num

所以 fs_obs 是**新视图**，不改老契约。等它样本够了再决定是否整体切换。

坐标永远从官方几何恒等式算
--------------------------
    左 + 右 = 15.5000   恒定（场地宽，实测 8 个方向都对）
    上 + 下 = 2.7764 ~ 3.1364（纵深）
    u = distance_from_left - 15.5/2          → [-7.75, +7.75]
    v = distance_from_bottom - (上+下)/2      → 纵深居中
**不要**用 `distance_x/z` 或 `pos` 自算 —— 那两个字段在 dump 里有时缺席，
而 from_left/right/top/bottom 实测每帧都齐。
"""

from __future__ import annotations

import math

SPAN_U = 15.5000        # 场地宽（官方恒等式实测）
DIST_NORM = 15.727      # 场地对角线，来自 field_norm.BOX

# ---- 观测槽位（顺序即向量下标，改动必须同步 FS_DIM） ----------------------
FS_NAMES = (
    "hp_s", "hp_o", "hp_diff",            # 0 1 2   双方血量比例与差
    "mp_s", "mp_o",                       # 3 4     奥义点（0~4 → 0~1）
    "u_s", "v_s",                         # 5 6     我方位置（归一化）
    "u_o", "v_o",                         # 7 8     对手位置
    "dist",                               # 9       地面距离（归一化）
    "rel_cos", "rel_sin",                 # 10 11   相对方向（连续量，替代布尔朝向）
    "prot_o",                             # 12      对手保护等级（0~3 → 0~1）
    "stun_s", "stun_o",                   # 13 14   硬直帧
    "combo_o",                            # 15      对手连击数
    "liedown_o", "canhit_o",              # 16 17   对手倒地 / 可被命中
    "cd1_s", "cd2_s", "cd3_s", "cdsub_s",  # 18 19 20 21   我方 CD（秒/15 归一）
    "cd1_o", "cd2_o", "cd3_o",             # 22 23 24 对手 CD
    "frame_s", "frame_o",                  # 25 26   cur_skill.cur_frame
    "stage_s", "stage_o",                  # 27 28   cur_skill.frame_stage
    "act_s", "act_o",                      # 29 30   cur_skill.actionID
    "inp_s",                              # 31      available_frame_input 非空
    "sk1_s", "sk2_s", "sk3_s",            # 32 33 34 skill{1,2,3}_skill_left
    "itm_s", "psy_s",                      # 35 36   item/psy skill left
    "T", "B",                              # 37 38   纵深上下（原始，归一化）
)
FS_DIM = len(FS_NAMES)

CD_NORM = 15.0          # 最长 CD（替身 15 s，用户 m33044）


def _f(x, d=0.0):
    """安全转 float。

    ★ `proto_dump.decode_fighter` 在**同一 field 出现多次**时给的是 list
      （repeated field，或解析时把两个相邻消息读成同一条）。直接 `float(list)`
      抛 TypeError，被 except 吞掉后返回 0.0 —— 这是**静默假数据**，
      比报错危险得多（历史上 `nrt_env` 就因为这个把 terminated 恒置真，
      采集只跑了 12 步）。所以这里显式取第一个能转的值。
    """
    if isinstance(x, (list, tuple)):
        for v in x:
            r = _f(v, None)
            if r is not None:
                return r
        return d
    try:
        v = float(x)
        return d if v != v else v      # NaN 也退回默认
    except Exception:
        return d


def _uv_of(side):
    """从 side dict 算 (u, v)。优先用官方 from_left/right/top/bottom 恒等式。"""
    L = side.get("distance_from_left")
    R = side.get("distance_from_right")
    T = side.get("distance_from_top")
    B = side.get("distance_from_bottom")
    if L is not None and R is not None:
        u = _f(L) - SPAN_U / 2.0
        if T is not None and B is not None:
            v = _f(B) - (_f(T) + _f(B)) / 2.0
        else:
            v = 0.0
        return u, v, _f(T), _f(B), True
    # 退化：只用 distance_x（部分局里 from_* 会缺）
    dx = side.get("distance_x")
    dz = side.get("distance_z")
    if dx is not None:
        return _f(dx), _f(dz), 0.0, 0.0, False
    return None, None, 0.0, 0.0, False


def _cs(side):
    """取 cur_skill 子消息（proto_dump 解出来是 {'nested': N} 形式）。"""
    v = side.get("cur_skill")
    return v if isinstance(v, dict) else {}


def build(self_st, opp_st):
    """两个官方 FighterState dict → (vec[FS_DIM], info)。

    `info` 里带 `pos_ok`（坐标是否来自官方恒等式）、`why`（失败原因）。
    坐标不可用时**返回 None**，绝不兜 0 —— 历史上「兜 0.0 而不是 None」
    曾让整批数据静默变成假真值（`nrt_env` 的 terminated 一直被误触发）。
    """
    if not self_st or not opp_st:
        return None, {"pos_ok": False, "why": "缺 FighterState"}

    hp_s = _f(self_st.get("hp")) / 3105960.0
    hp_o = _f(opp_st.get("hp")) / 3105960.0
    mp_s = min(1.0, _f(self_st.get("mp")) / 4.0)
    mp_o = min(1.0, _f(opp_st.get("mp")) / 4.0)

    u_s, v_s, T_s, B_s, ok_s = _uv_of(self_st)
    u_o, v_o, T_o, B_o, ok_o = _uv_of(opp_st)
    if not ok_s or not ok_o or u_s is None or u_o is None:
        return None, {"pos_ok": False, "why": "官方坐标字段缺失"}

    du = u_o - u_s
    dv = v_o - v_s
    d = math.hypot(du, dv)

    cs_s = _cs(self_st)
    cs_o = _cs(opp_st)
    inp = self_st.get("available_frame_input") or []

    vec = [
        hp_s, hp_o, hp_s - hp_o,
        mp_s, mp_o,
        u_s / (SPAN_U / 2.0), v_s / (SPAN_U / 2.0),
        u_o / (SPAN_U / 2.0), v_o / (SPAN_U / 2.0),
        min(1.0, d / DIST_NORM),
        (du / d) if d > 1e-6 else 0.0,
        (dv / d) if d > 1e-6 else 0.0,
        min(1.0, _f(opp_st.get("protection_level")) / 3.0),
        min(1.0, _f(self_st.get("stun_frame")) / 30.0),
        min(1.0, _f(opp_st.get("stun_frame")) / 30.0),
        min(1.0, _f(opp_st.get("hit_combo_num")) / 20.0),
        1.0 if opp_st.get("is_liedown") else 0.0,
        1.0 if opp_st.get("can_be_hit") else 0.0,
        min(1.0, _f(self_st.get("skill1_cd")) / CD_NORM),
        min(1.0, _f(self_st.get("skill2_cd")) / CD_NORM),
        min(1.0, _f(self_st.get("skill3_cd")) / CD_NORM),
        min(1.0, _f(self_st.get("substitute_cd")) / CD_NORM),
        min(1.0, _f(opp_st.get("skill1_cd")) / CD_NORM),
        min(1.0, _f(opp_st.get("skill2_cd")) / CD_NORM),
        min(1.0, _f(opp_st.get("skill3_cd")) / CD_NORM),
        min(1.0, _f(cs_s.get("cur_frame")) / 60.0),
        min(1.0, _f(cs_o.get("cur_frame")) / 60.0),
        min(1.0, _f(cs_s.get("frame_stage")) / 20.0),
        min(1.0, _f(cs_o.get("frame_stage")) / 20.0),
        min(1.0, _f(cs_s.get("actionID")) / 200.0),
        min(1.0, _f(cs_o.get("actionID")) / 200.0),
        1.0 if inp else 0.0,
        min(1.0, _f(self_st.get("skill1_skill_left")) / 3.0),
        min(1.0, _f(self_st.get("skill2_skill_left")) / 3.0),
        min(1.0, _f(self_st.get("skill3_skill_left")) / 3.0),
        min(1.0, _f(self_st.get("item_skill_left")) / 3.0),
        min(1.0, _f(self_st.get("psy_skill_left")) / 3.0),
        min(1.0, _f(T_s) / 4.0),
        min(1.0, _f(B_s) / 4.0),
    ]
    return vec, {"pos_ok": True, "why": "ok", "dist_raw": d}


def check(vec):
    """体检一帧。返回 (ok, why)。"""
    if vec is None:
        return False, "空向量"
    if len(vec) != FS_DIM:
        return False, "维度 %d != %d" % (len(vec), FS_DIM)
    for i, v in enumerate(vec):
        if v != v:
            return False, "第 %d 维 NaN（%s）" % (i, FS_NAMES[i])
        if abs(v) > 1e6:
            return False, "第 %d 维越界 %.3g" % (i, v)
    return True, "ok"


def names():
    return list(FS_NAMES)
