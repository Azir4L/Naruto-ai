#!/usr/bin/env python
"""
build_bc.py —— 从 JSONL 采集数据直接构建 BC 训练集（无需录屏）

为什么需要这个
--------------
`train/dataset.py` 的 `DemoDataset` 读的是 `.npz`（含 frames 图像 + actions + numeric），
那是旧「视觉路线」的产物。现在状态全部走内存（`nrt_state` / `orb_mem`），
采集脚本 `nrt_rollout.collect_pipelined` 输出的是 **JSONL**：
    {"t","i","pid","hp_s","hp_o","action","owner","dmg_dealt","dmg_taken","burst","orbs"}

这中间缺一个转换器。本文件就是它：把 JSONL 拼成 (state[24], action, reward) 三元组，
直接喂给 `train_bc.py` 与 `train_ppo.py`（它们的网络是纯数值的 `ValueCritic` 或
22 维 policy，不需要图像）。

状态向量的构造**以 `runtime/nrt_env.py` 的 `STATE_KEYS` 为唯一权威**。
（2026-11-04 修正：本文件此前自称「完全一致」，实际 v[19..22] 填的是
 dmg_dealt/dmg_taken/action/22/t/60，与 nrt_env 的 dist/facing/rel_sin/opp_protect
 完全不同 —— 两套同名不同义的 24 维。现按 nrt_env.STATE_KEYS 逐项对齐。）

    v[ 0] hp_self         self/bin           真实
    v[ 1] hp_opp          opp/bin            真实
    v[ 2] hp_diff         self-opp           真实
    v[ 3] chakra_self     orbs/4             真实
    v[ 4] chakra_opp      orbs_opp/4         JSONL 无 → 常量 1.0
    v[ 5] in_range        dist < HIT_RANGE   由 loc 计算，无 loc → NaN
    v[ 6] sub_ready       受击且有豆          可推
    v[ 7] sub_cd          —                   可推（粗）
    v[ 8..12] btn_attack/skill1/skill2/skill3/sub  可推（粗）
    v[13] item_summon     —                   常量 1.0
    v[14] item_scroll     —                   常量 1.0
    v[15] self_x          norm_uv             由 loc，无 loc → NaN
    v[16] self_y          norm_uv             由 loc，无 loc → NaN
    v[17] opp_x           norm_uv             由 loc，无 loc → NaN
    v[18] opp_y           norm_uv             由 loc，无 loc → NaN
    v[19] dist            ground_dist/DIST_NORM  由 loc，无 loc → NaN
    v[20] facing          方位角 cos           由 loc，无 loc → NaN
    v[21] rel_sin         方位角 sin           由 loc，无 loc → NaN
    v[22] opp_protect     —                   0.0（暂无内存来源）
    v[23] no_hit_time     —                   0.0

**关键约束：位置类 8 维（5,15..21）没有 loc 时写 NaN，不写 0。**
写 0 等于告诉模型「角色就在原点、敌人也贴着」，这会把 BC 训成「永远贴脸」。
`build()` 返回的 `usable` 布尔数组标出坐标非 NaN 的样本，训练侧只在这些行上算损失。

用法
----
    py build_bc.py --in ../.cap --out ../data/bc.npz
    py build_bc.py --in ../.cap --out ../data/bc.npz --ninja sashuke
    py build_bc.py --stats            # 只看数据分布
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

STATE_DIM = 24
NUM_ACTIONS = 22

# 位置类 8 维：坐标源失效时必须是 NaN（见 runtime/obs_contract.POS_IDX）
POS_DIMS = (5, 15, 16, 17, 18, 19, 20, 21)

# 统一入口：任何「24 维」都必须过这里，不允许本文件再自定义一份语义
import sys as _sys, os as _os
_RT = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "runtime")
if _RT not in _sys.path:
    _sys.path.insert(0, _RT)
import obs_contract as OC          # noqa: E402  (契约的唯一权威)
import field_norm as _FN           # noqa: E402
import nrt_env as _E               # noqa: E402

assert OC.STATE_DIM == STATE_DIM == _E.STATE_DIM
assert tuple(OC.POS_IDX) == POS_DIMS, "obs_contract.POS_IDX 与 build_bc 不一致"

# 动作名 -> 索引（与 runtime/nrt_actions.py 一致）
ACTION_IDX = {
    "N": 0, "NE": 1, "E": 2, "SE": 3, "S": 4, "SW": 5, "W": 6, "NW": 7,
    "still": 8, "noop": 8, "wait": 8,
    "attack": 9, "skill1": 10, "skill2": 11, "skill3": 12,
    "substitute": 13, "sub": 13, "extra": 14,
    "summon": 15, "scroll": 16,
    "c1a": 17, "c1c2": 18, "c2a": 19, "c3c2": 20, "c3a": 21,
}

# 哪些维度是「真实可推」；其余是常量占位或条件可用
AVAILABLE = {
    0: "hp_self", 1: "hp_opp", 2: "hp_diff",
    3: "chakra_self",
    6: "sub_ready", 7: "sub_cd",
    8: "btn_attack", 9: "btn_skill1", 10: "btn_skill2",
    11: "btn_skill3", 12: "btn_sub",
}
# 恒定占位：训练时建议屏蔽
CONST_DIMS = [4, 13, 14, 22, 23]


def load_jsonl(paths):
    recs = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    recs.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    recs.sort(key=lambda r: (r.get("pid", 0), r.get("t", 0.0)))
    return recs


def to_state(rec, prev, dt):
    """把一条 JSONL 记录变成 24 维状态向量。

    ★ 2026-11-04 修正：这里原先自称「与 nrt_env.STATE_DIM=24 完全一致」，
      实际上 v[19..22] 填的是 dmg_dealt / dmg_taken / action/22 / t/60，
      而 nrt_env 的 v[19..22] 是 dist / facing / rel_sin / opp_protect。
      **两套同名不同义的 24 维** —— 用它训出来的模型直接喂 NrtEnv 会全错位。
      现在严格按 nrt_env.STATE_KEYS 的语义填，并消费 rollout 新存的 `loc`。
      没有 loc 的记录：位置类维度写 NaN（不是 0），训练侧按 mask 丢掉，
      绝不把「坐标丢了」伪装成「坐标就在原点」。
    """
    # ★ 2026-11-04 修根因：采集器（autoplay/yield_panel）落盘的 `obs` 是
    #   `nrt_env.observe()` 的**原始输出**，那就是契约本身。只要它存在，
    #   就必须原样使用 —— 任何「再算一遍」都是在制造第二套定义，
    #   两次计算之间的差异（裁剪、包围盒版本、四舍五入、半帧失效）就是
    #   训练/部署对不上的来源。实测重算与录制值在 v[17]/v[18] 上 31.6%/66.0%
    #   的行不同，最大偏差 2.49（越出 [0,1]）。
    _obs = rec.get("obs")
    if isinstance(_obs, (list, tuple)) and len(_obs) == STATE_DIM:
        v = np.array([np.nan if x is None else float(x) for x in _obs], np.float32)
        v[~np.isfinite(v)] = np.nan
        a = rec.get("action")
        if isinstance(a, int):
            ai = a if 0 <= a < NUM_ACTIONS else 8
        elif isinstance(a, str) and a.startswith("move_"):
            try:
                ai = int(a.split("_", 1)[1])
            except Exception:
                ai = 8
        else:
            ai = ACTION_IDX.get(a, 8)
        return v, ai

    v = np.zeros(STATE_DIM, dtype=np.float32)
    hp_s = float(rec.get("hp_s") or 0.0)
    hp_o = float(rec.get("hp_o") or 0.0)
    orbs = rec.get("orbs")
    orb = int(orbs) if isinstance(orbs, int) else 4

    v[0] = np.clip(hp_s, 0, 1)
    v[1] = np.clip(hp_o, 0, 1)
    v[2] = np.clip(hp_s - hp_o, -1, 1)
    v[3] = min(max(orb / 4.0, 0.0), 1.0)     # 我方奥义点（内存实测值）
    v[4] = 1.0                                # 对手奥义点：JSONL 无 → 占位 1.0

    # autoplay 的字段名是 dmg（单数），旧 rollout 才是 dmg_dealt/dmg_taken
    dmg_dealt = float(rec.get("dmg_dealt", rec.get("dmg")) or 0.0)
    dmg_taken = float(rec.get("dmg_taken") or 0.0)

    # 按钮可用度：技能按「上一个动作 + 已知 CD」粗推，普攻恒可用
    a = rec.get("action")
    cd_map = {"attack": 0.25, "skill1": 1.2, "skill2": 3.0, "skill3": 12.0,
              "substitute": 5.0, "sub": 5.0}
    since = {}
    for name, cd in cd_map.items():
        since[name] = 1.0
    if prev is not None and prev.get("action") in cd_map:
        el = dt
        cd = cd_map[prev["action"]]
        since[prev["action"]] = min(1.0, el / cd) if cd > 0 else 1.0
    # 替身：nrt_env 的 v[6] 是「CD 好了」（sub_cd <= 0），v[7] 是剩余 CD 归一化
    # （0=可用，1=满 CD）。旧实现用「这一拍掉血了吗」当可用度 —— 那是替身的
    # **使用条件**，不是可用度；实测录制值 v[6] 恒 1.0、派生值恒 0.0，语义相反。
    since_sub = since["substitute"]
    v[6] = 1.0 if since_sub >= 1.0 else 0.0
    v[7] = float(1.0 - since_sub)
    v[8] = 1.0
    v[9] = since["skill1"]
    v[10] = since["skill2"]
    v[11] = since["skill3"]
    v[12] = since_sub

    # ---- 位置类：[5] in_range, [15..18] self/opp uv, [19] dist, [20] cos, [21] sin ----
    for i in POS_DIMS:
        v[i] = np.nan
    loc = rec.get("loc")
    if isinstance(loc, dict) and rec.get("pos_ok", True)             and loc.get("self") and loc.get("opp"):
        try:
            s_xyz = tuple(float(x) for x in loc["self"])
            o_xyz = tuple(float(x) for x in loc["opp"])
            du, dv = _FN.norm_uv(s_xyz)
            ou, ov = _FN.norm_uv(o_xyz)
            rs, rc = _FN.rel_dir(s_xyz, o_xyz)
            dist = _FN.ground_dist(s_xyz, o_xyz)
            # ★ 必须和 nrt_env.observe() 逐位一致：uv 走 _clip01，dist 走 DIST_NORM。
            #   旧实现直接写裸 uv（实测出到 2.49 / -0.08），违反 [0,1] 的
            #   observation_space，等同于给模型喂另一种量纲的「同一维」。
            v[5] = 1.0 if dist < _E.HIT_RANGE else 0.0
            v[15] = _E._clip01(du)
            v[16] = _E._clip01(dv)
            v[17] = _E._clip01(ou)
            v[18] = _E._clip01(ov)
            v[19] = _E._clip01(dist / float(_E.DIST_NORM))
            v[20] = float(rc)
            v[21] = float(rs)
        except Exception:
            for i in POS_DIMS:
                v[i] = np.nan

    v[14] = 1.0    # item_scroll：JSONL 无 → 占位
    v[13] = 1.0    # item_summon：JSONL 无 → 占位
    v[22] = 0.0    # opp_protect：暂无内存来源
    v[23] = 0.0    # no_hit_time：JSONL 无 → 0（有 hurt/dealt 时可由上层重算）

    # ★ autoplay.py 写的动作名是 `move_0..move_7`（直接是动作索引），
    # 而 ACTION_IDX 只认 `N/NE/.../NW`。不做这层归一化的话，
    # 13600 条样本会被全部映射成 8（still）—— 2026-11-04 实测踩到。
    if isinstance(a, int):
        # autoplay / nrt_rollout 写的是整数动作索引，直接用
        ai = a if 0 <= a < 22 else 8
    elif isinstance(a, str) and a.startswith("move_"):
        try:
            ai = int(a.split("_", 1)[1])
        except Exception:
            ai = 8
    else:
        ai = ACTION_IDX.get(a, 8)
    return v, ai


def build(paths, tag="", drop_still=False):
    recs = load_jsonl(paths)
    if not recs:
        raise SystemExit("没有数据")

    states, actions, rewards, next_states, dones = [], [], [], [], []
    prev = None
    prev_t = None
    for rec in recs:
        t = float(rec.get("t") or 0.0)
        dt = (t - prev_t) if prev_t is not None else 0.1667
        dt = max(min(dt, 2.0), 1e-3)
        s, ai = to_state(rec, prev, dt)
        dd = float(rec.get("dmg_dealt", rec.get("dmg")) or 0.0)
        dtk = float(rec.get("dmg_taken") or 0.0)
        r0 = rec.get("reward")
        r = float(r0) if r0 is not None else (30.0 * dd - 25.0 * dtk / 3.0)
        states.append(s)
        actions.append(ai)
        rewards.append(r)
        prev = rec
        prev_t = t

    S = np.stack(states)
    A = np.array(actions, dtype=np.int64)
    if drop_still:
        keep = A != 8
        if keep.sum() >= 200:
            S = S[keep]
            actions = [a for a, k in zip(actions, keep) if k]
            rewards = [r for r, k in zip(rewards, keep) if k]
            A = A[keep]
    R = np.array(rewards, dtype=np.float32)
    # next_state = 下一条；最后一条用自己
    NS = np.vstack([S[1:], S[-1:]])
    D = np.zeros(len(S), dtype=np.float32)

    # ---- 坐标缺失统计（2026-11-04）----
    # 位置类维度为 NaN 的样本不能进 BC 损失：它们代表的不是「在原点」，
    # 而是「那一刻坐标源是死的」。静默当 0 会把模型训成「永远贴脸」。
    pos_nan = ~np.isfinite(S[:, list(POS_DIMS)]).all(axis=1)
    n_bad = int(pos_nan.sum())
    # 契约体检：越界/非有限一律不进训练（位置越界说明归一化坏了，不是「极端值」）
    ok_dim = np.isfinite(S).all(axis=1)
    in_box = np.ones(len(S), dtype=bool)
    for i in list(range(24)):
        if i in POS_DIMS and i in (5, 15, 16, 17, 18, 19):
            in_box &= (S[:, i] >= -1e-6) & (S[:, i] <= 1.0 + 1e-6)
        elif i in (20, 21):
            in_box &= (S[:, i] >= -1.0 - 1e-6) & (S[:, i] <= 1.0 + 1e-6)
    usable = ok_dim & in_box
    n_bad += int((~usable & ~pos_nan).sum())
    print("[build_bc] %s 样本 %d  动作分布 %s"
          % (tag or "all", len(S),
             {k: int(v) for k, v in zip(*np.unique(A, return_counts=True))}))
    # 注意：这一行的「坐标可用」字样被 train/pipeline.py 的正则消费（<80% 即中断），
    # 改文案会静默绕过那道闸，所以措辞固定。
    print("[build_bc] 坐标可用 %d / %d (%.0f%%)%s"
          % (int(usable.sum()), len(S), 100.0 * usable.mean(),
             ("  ★ 有 %d 条坐标缺失/越界，已标记在 usable 里" % n_bad) if n_bad else ""))
    print("[build_bc] 奖励 mean %.3f  std %.3f  正奖励比例 %.2f"
          % (R.mean(), R.std(), (R > 0).mean()))
    return {"states": S, "actions": A, "rewards": R,
            "next_states": NS, "dones": D, "usable": usable}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="../.cap")
    ap.add_argument("--glob", dest="pat", default="rollout*.jsonl",
                    help="文件名通配（默认 rollout*.jsonl，采集器产出是 teach-*.jsonl）")
    ap.add_argument("--out", default="../data/bc.npz")
    ap.add_argument("--tag", default="")
    ap.add_argument("--stats", action="store_true", help="只打印分布，不写文件")
    ap.add_argument("--drop-still", action="store_true",
                    help="丢掉 still 帧（采集器在技能前摇期间发的空动作）。"
                         "still 占三分之一以上，BC 会退化成「预测什么都不做」。")
    args = ap.parse_args()

    paths = sorted(glob.glob(os.path.join(args.inp, args.pat)))
    if not paths:
        raise SystemExit("目录里没有 %s: %s" % (args.pat, args.inp))
    ds = build(paths, args.tag or os.path.basename(args.out),
               drop_still=args.drop_still)

    if args.stats:
        return
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(args.out, **ds)
    print("[build_bc] 写出", args.out,
          "%.1f KB" % (os.path.getsize(args.out) / 1024))
    print("[build_bc] 契约来源: 录制 obs（nrt_env.observe 原始输出）优先，"
          "缺 obs 时按 nrt_env 语义重算并裁剪")
    print("[build_bc] 可用维度:", sorted(AVAILABLE.values()))
    print("[build_bc] 位置类维度:", POS_DIMS, "（无 loc 时写 NaN，训练侧按 usable 掩码）")
    print("[build_bc] 常量占位维度:", CONST_DIMS, "（训练时建议屏蔽）")


# ---------------------------------------------------------------- 契约自检

def selftest(glob_pat="teach-*.jsonl"):
    """跑一遍契约单测。任何一条不通过就是「两套 24 维」复发。

    用法：py build_bc.py --selftest
    检查项：
      1. build_bc.to_state() 与采集器落盘的 obs 逐位一致（obs 存在时）
      2. build_bc 派生的位置类维度与 nrt_env 的算法逐位一致（obs 缺失时）
      3. 位置类维度要么全有限、要么全 NaN（不允许「半帧有效」）
      4. 归一化范围：v[5,15..19] ∈ [0,1]，v[20..21] ∈ [-1,1]
      5. nrt_env._clip01 不再把 NaN 变成 1.0
    """
    import argparse as _ap
    import glob as _g
    files = sorted(_g.glob(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                         "..", ".cap", glob_pat)))
    if not files:
        print("[selftest] 找不到 .cap/%s，跳过数据类检查" % glob_pat)
    fails = []

    # 5. _clip01
    for x, want in ((float("nan"), "nan"), (2.0, 1.0), (-1.0, 0.0), (0.5, 0.5)):
        got = _E._clip01(x)
        ok = (got != got) if want == "nan" else abs(got - want) < 1e-9
        if not ok:
            fails.append("nrt_env._clip01(%r) = %r，期望 %r" % (x, got, want))

    if files:
        n = n_obs = n_der = 0
        max_dev_obs = max_dev_der = 0.0
        for f in files:
            prev, pt = None, None
            for line in open(f, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                t = float(rec.get("t") or 0.0)
                dt = max(min((t - pt) if pt is not None else 0.1667, 2.0), 1e-3)
                v, _ai = to_state(rec, prev, dt)
                prev, pt = rec, t
                n += 1
                fin = np.isfinite(v)
                # 3. 位置类整块有效或整块 NaN
                pos_fin = fin[list(POS_DIMS)]
                if pos_fin.any() and not pos_fin.all():
                    fails.append("%s: 位置类半帧有效 %r" % (os.path.basename(f), pos_fin.tolist()))
                    break
                # 4. 范围
                if pos_fin.all():
                    lo, hi = v[[5, 15, 16, 17, 18, 19]], v[[20, 21]]
                    if lo.min() < -1e-6 or lo.max() > 1 + 1e-6:
                        fails.append("%s: 归一化越界 %.4f..%.4f" % (os.path.basename(f), lo.min(), lo.max()))
                    if hi.min() < -1 - 1e-6 or hi.max() > 1 + 1e-6:
                        fails.append("%s: 朝向越界 %.4f..%.4f" % (os.path.basename(f), hi.min(), hi.max()))
                # 1. 与录制 obs 一致
                o = rec.get("obs")
                if isinstance(o, (list, tuple)) and len(o) == STATE_DIM:
                    n_obs += 1
                    o = np.array([np.nan if x is None else float(x) for x in o], np.float32)
                    if np.isfinite(o).all():
                        max_dev_obs = max(max_dev_obs, float(np.abs(v - o).max()))
                elif isinstance(rec.get("loc"), dict):
                    # 2. 与 nrt_env 算法一致（无 obs 时走派生路径）
                    n_der += 1
                    L = rec["loc"]
                    s_xyz, o_xyz = tuple(L["self"]), tuple(L["opp"])
                    du, dv = _FN.norm_uv(s_xyz); ou, ov = _FN.norm_uv(o_xyz)
                    rs, rc = _FN.rel_dir(s_xyz, o_xyz); d = _FN.ground_dist(s_xyz, o_xyz)
                    ref = np.array([1.0 if d < _E.HIT_RANGE else 0.0,
                                    _E._clip01(du), _E._clip01(dv), _E._clip01(ou), _E._clip01(ov),
                                    _E._clip01(d / _E.DIST_NORM), rc, rs], np.float32)
                    max_dev_der = max(max_dev_der, float(np.abs(v[list(POS_DIMS)] - ref).max()))
        print("[selftest] 扫描 %d 条：带 obs %d 条、走派生 %d 条" % (n, n_obs, n_der))
        print("[selftest] 与录制 obs 最大偏差 %.3g（必须 0）" % max_dev_obs)
        print("[selftest] 派生路径与 nrt_env 最大偏差 %.3g（必须 < 1e-6）" % max_dev_der)
        if n_obs and max_dev_obs > 1e-6:
            fails.append("build_bc 与录制 obs 不一致：%.4f" % max_dev_obs)
        if n_der and max_dev_der > 1e-6:
            fails.append("派生路径与 nrt_env 不一致：%.4f" % max_dev_der)

    if fails:
        print("[selftest] FAIL %d 项：" % len(fails))
        for x in fails[:10]:
            print("   -", x)
        return 1
    print("[selftest] PASS 24 维契约一致")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(selftest())
    main()
