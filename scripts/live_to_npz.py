# -*- coding: utf-8 -*-
"""把 .cap/live/live-*.jsonl（常驻采集器产物）转成 BC 训练 npz。

口径（与 train/build_bc_atk.py 对齐，但只保留能严格自洽的部分）：
  · 分组 groups = 文件名#rd#段号 —— 按"回合"和"决策段"切，绝不按帧
  · 样本单位 = **决策段首拍**（长按段合并成 1 个样本），不是逐拍
  · 状态 = 段首那一刻的 24 维（pvp_record.build24），**CD 位取段首前一拍**
    （AQ6/§54.6 实测：CD ready 1->0 与 aid 跳变同一拍，用当拍=标签泄漏）
  · 标签 = 段首 aid 映射（AID 39 并入普攻，见 DEAD_ENDS AQ3）
  · 走位/静止 = 用 pos 差分反推（内存没有方向码，但位移有 8 方向）

用法：
  py -u scripts/live_to_npz.py --out data/bc_live.npz
"""
import os, sys, json, glob, math, argparse

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "runtime"))

import numpy as np
import pvp_record as PR
import obs_contract as OC
import obs_sub as OS       # 子技能/派生技 8 维（35 -> 43），2026-12-13 新增
import obs_spec as OBS     # 离线/在线共用构建器（P1-6）
import ninja_identity as NI  # 真实 resID 身份一热（可选，--use-ninja）
import item_identity as II  # 秘卷/通灵身份+特征（可选，--use-items）
import action_history as AH  # 上一拍/对手动作类型 one-hot（可选，--use-actions）

# aid -> 动作索引（nrt_actions：0..7 走位 / 8 静止 / 9 普攻 / 10 一技能 / 11 二技能
#                    13 替身 / 15 通灵 / 16 秘卷）
# ★ 2026-12-13 22:50 修正：39 从 9(普攻) 改成 12(奥义)。
#   证据（七局 14,183 拍，.tmp/_aidsem.py + 冷却跃变法交叉验证）：
#   - aid=39 段 31 个，atk=1 占 100%，段长中位 9 / 最大 159 拍；
#   - 我方 ult 槽「[0,total,1] → [>0,total,0]」跃变 28 次，同时刻 aid=39 占 28/28；
#   - 反观一技能跃变 62 次里 aid=38 只占 52，秘卷跃变 52 次里 aid=40 占 46 —— 39 对 ult 是 1:1。
#   旧注释「39 = 普攻后续（AQ3）」是错的，已作废（见 DEAD_ENDS AS 节）。
AID_ACT = {4: 9,              # 普攻（atk=1 占 99%，132 段，中位 9 拍）
           39: 12,            # 奥义（原误标 9）
           38: 10,           # 一技能（atk=1 占 99%，109 段）
           37: 11,           # 二技能（atk=1 占 100%，31 段）
           46: 13,           # 替身（atk=1 占 100%，55 段，段长≤6）
           41: 15,           # 通灵（atk=1 占 100%，18 段，段长≤5）
           40: 16,           # 秘卷（atk=1 占 100%，46 段，段长≤4）
           # ★ 2026-12-13 23:4x（子技能进观测）：47 = 子技能/派生技 → 14（nrt_actions.EXTRA）
           #   证据：11 局 18,613 拍里 aid=47 我方 7 段 / 对手 99 拍；
           #   47 段期间 cds.sub2 恒 [0,0,1]（子技能在本批忍者不走独立 CD 槽），
           #   门控在 skill2 的 CD 上（223020 那段的 47 连 14 拍 skill2 正在倒计时）。
           #   旧行为：:263 的 else 分支直接 continue，这 7 个决策段被静默丢掉。
           47: 14}
# 受击/倒地/非我方决策：不产生样本
AID_HURT = {6, 12, 13}
# 走位候选（无方向码，靠 pos 差分）
AID_FREE = {0, 1}

DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
MOVE_EPS = 0.05          # 米；低于此视为静止（与 build_bc_atk --move-fix-eps 同口径）
DIST_NORM = PR.DIST_NORM


def _q8(dx, dz):
    ang = math.degrees(math.atan2(dx, dz)) % 360.0
    return int((ang + 22.5) // 45) % 8


# ★ 2026-12-13 23:0x：按忍者分训的前提 —— 每个样本要带「这是哪个忍者」。
#   身份来源两级：
#     1) 采集器 _meta.ninja.self（resID，actor+0x80，2026-12-13 之后的新语料才有）
#     2) 老语料没有 resID ⇒ 用我方 CD 总时长组合指纹 ninfp（同忍者=同组合）
#   两者都写进 npz 的 ninja 数组，交给自己决定按什么粒度切训练集。
NINJA_NAMES = {}
try:
    with open(os.path.join(_ROOT, "models", "ninja_names.json"), encoding="utf-8") as _fn:
        NINJA_NAMES = json.load(_fn)
except Exception:
    NINJA_NAMES = {}


def ninja_name(resid):
    if not resid:
        return None
    return NINJA_NAMES.get(str(resid).split("_")[0])


def meta_of(path):
    """读第一行 _meta。老文件可能没有，返回 {}。"""
    try:
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if "_meta" in r or "_start" in r:
                return r
            return {}
    except Exception:
        pass
    return {}


def fp_of_rows(rows):
    """我方 CD 总时长组合指纹 = 这一局「是哪个忍者/配置」。

    ★ 2026-12-13 23:1x 修正：单拍算指纹不可靠 —— 实测 220957 这一个文件里
    出现 7 种指纹（1205/698/427...），因为假活拍 / 链重建拍的 cds 缺槽。
    必须**整局所有拍投众数**，并要求该 total 覆盖 >=30% 的拍才采信。
    """
    from collections import Counter
    if not rows:
        return None
    cnt = {}
    n_ok = 0
    for r in rows:
        d = r.get("cds") or {}
        if not d:
            continue
        n_ok += 1
        for k, v in d.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2 and v[1]:
                cnt.setdefault(k, Counter())[int(v[1])] += 1
    if not cnt or n_ok == 0:
        return None
    sig = {}
    for k, c in cnt.items():
        tot, hit = c.most_common(1)[0]
        if hit >= max(3, 0.30 * n_ok):
            sig[k] = tot
    if not sig:
        return None
    h = 0
    for k in sorted(sig):
        h = (h * 131 + ord(k[0]) * 7 + sig[k]) & 0xFFFFFFFF
    return "fp:%08x" % h


def load_frames(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if "_end" in r or "_start" in r:
            continue
        if "aid" not in r:
            continue
        rows.append(r)
    return rows


def S_of(r, side=0):
    """兼容入口：实现统一在 runtime/obs_spec.py。"""
    return OBS.S_of(r, side)


def cds_to_dict(d):
    """兼容入口：实现统一在 runtime/obs_spec.py。"""
    return OBS.cds_to_dict(d)


def _cd_ready_bits(cd):
    """兼容入口：实现统一在 runtime/obs_spec.py。"""
    return OBS._cd_ready_bits(cd)


def obs_at(rows, i, dim=24, nh=None):
    """兼容入口：第 i 拍状态（24/35/43），唯一实现在 runtime/obs_spec.py。"""
    return OBS.obs_at(rows, i, dim=dim, nh=nh)


def obs24_at(rows, i, nh=None):
    """兼容入口：第 i 拍 24 维，唯一实现在 runtime/obs_spec.py。"""
    return OBS.obs24_at(rows, i, nh=nh)


HURT_AFTER_WIN = 2.5
HURT_BONUS = 0.1
OUTCOME_REWARD = 1.0


def round_outcomes(rows):
    """每回合结局：对手真死且我方未死=+1；我方真死且对手未死=-1；否则 0。death 只认 low byte。"""
    out = {}
    for r in rows:
        rd = r.get("rd")
        aid = r.get("aid") or [0, 0]
        d = r.get("dead") or [0, 0]
        try:
            sd = bool((int(d[0] or 0)) & 0xff) or int(aid[0] or 0) == 7
            od = bool((int(d[1] or 0)) & 0xff) or int(aid[1] or 0) == 7
        except (TypeError, ValueError):
            sd = od = False
        cur = out.setdefault(rd, [False, False])
        cur[0] = cur[0] or sd
        cur[1] = cur[1] or od
    res = {}
    for rd, (sd, od) in out.items():
        res[rd] = 1.0 if (od and not sd) else (-1.0 if (sd and not od) else 0.0)
    return res


def hurt_after(rows, i0, rd):
    """本段起点 i0 之后 2.5s 内（同回合）对手是否进入受击/硬直 aid∈AID_HURT。评价代理，非因果。"""
    t0 = rows[i0].get("t")
    try:
        t0 = float(t0)
    except (TypeError, ValueError):
        return 0.0
    j = i0 + 1
    while j < len(rows):
        r = rows[j]
        if r.get("rd") != rd:
            break
        try:
            dt = float(r.get("t")) - t0
        except (TypeError, ValueError):
            j += 1
            continue
        if dt > HURT_AFTER_WIN + 1e-6:
            break
        a = r.get("aid") or [0, 0]
        if len(a) > 1 and a[1] in AID_HURT:
            return 1.0
        j += 1
    return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/live/live-*.jsonl")
    ap.add_argument("--out", default="data/bc_live.npz")
    ap.add_argument("--min-seg", type=int, default=1,
                    help="段长下限（拍）。默认 1 = 全留")
    ap.add_argument("--keep-still", action="store_true", default=True)
    ap.add_argument("--drop-hurt", action="store_true", default=True)
    ap.add_argument("--only-ninja", default=None,
                    help="只保留某个忍者：resID（如 90001）或 CD 指纹（如 fp:1a2b3c4d）")
    ap.add_argument("--stat-ninja", action="store_true", default=True,
                    help="打印每个忍者的样本数（分训可行性判据）")
    ap.add_argument("--obs", type=int, default=24, choices=(24, 35, 43),
                    help="状态宽度：24（原始）/35（+CD就绪+替身）/43（+子技能8维）")
    ap.add_argument("--use-ninja", action="store_true",
                    help="在 --obs 状态后追加真实 resID 身份一热（词表来自本批数据，旧指纹/None 落 UNK）")
    ap.add_argument("--use-items", action="store_true",
                    help="追加秘卷/通灵效果特征与身份一热（需采集行有 scroll_sid/summon_sid）")
    ap.add_argument("--use-actions", action="store_true",
                    help="追加 30 维动作历史（上一拍敌我动作+当拍对手动作类型 one-hot，不泄漏标签）")
    ap.add_argument("--hard-obs", action="store_true",
                    help="2026-12-17：动作历史改用硬观测版 107 维（99 + 8：对手受击/硬直字节 0x37c 等，需 --use-actions）")
    ap.add_argument("--reward-shaping", action="store_true",
                    help="2026-12-17：写回报通道。按回合 rd 末帧判胜负 + 对手受击 shaping 写 rewards/dones（默认仍全 0）")
    ap.add_argument("--seq-frames", type=int, default=0,
                    help="顺序实验：保存最近 K 拍状态+双方动作 one-hot 序列 seq_states (N,K,55)，默认 0 不保存")
    ap.add_argument("--keep-bad", action="store_true",
                    help="质量预筛回退开关：不剔除 garbage 局与坏帧样本（默认剔除，口径见 scripts/live_quality.py）")
    a = ap.parse_args()

    files = sorted(p for p in glob.glob(os.path.join(_ROOT, a.glob)) if not p.endswith('.input.jsonl'))
    if not files:
        raise SystemExit("没找到 %s" % a.glob)

    S, A, G, N, RID = [], [], [], [], []
    RS, RM, AHF = [], [], []
    SEQ = []
    RD, OUTCOME, HURT_AFTER, RKEY = [], [], [], []
    REW = []          # 每条样本 shaped reward（仅在 --reward-shaping 时非零）
    DONE = []         # 每条样本是否回合末
    OUTCOME = []      # 每条样本所属回合的结局：+1 胜 / -1 负 / 0 未知
    HURT_AFTER = []   # 对手在本段后 2.5s 内是否进入受击/硬直（评价代理，仅 --reward-shaping 写）
    stat = {"rows": 0, "segs": 0, "kept": 0, "hurt": 0, "no_pos": 0, "no_ninja": 0}
    per_ninja = {}
    for p in files:
        rows = load_frames(p)
        stat["rows"] += len(rows)
        base = os.path.basename(p)
        _bad = None
        if not a.keep_bad:
            import live_quality as LQ
            _bq = LQ.quality_of(rows)
            if _bq["verdict"] == "garbage":
                stat["garbage"] = stat.get("garbage", 0) + 1
                continue
            _bad = set(_bq["bad_rows"])
        # 忍者身份：resID 优先，老语料退回 CD 指纹
        _m = meta_of(p)
        _meta_resid = ((_m.get("ninja") or {}).get("self"))
        _fp = _m.get("ninja_fp") or (rows[0].get("ninfp") if rows else None) or fp_of_rows(rows)
        _meta_nid = str(_meta_resid) if _meta_resid else (_fp or "unknown")
        # 切段：同 rd 内 aid 不变即同一段
        segs = []
        cur = None
        for i, r in enumerate(rows):
            aid = (r.get("aid") or [None])[0]
            rd = r.get("rd")
            key = (rd, aid)
            if cur is not None and cur["key"] == key:
                cur["end"] = i
            else:
                if cur is not None:
                    segs.append(cur)
                cur = {"key": key, "start": i, "end": i, "rd": rd, "aid": aid}
        if cur is not None:
            segs.append(cur)
        stat["segs"] += len(segs)

        _nh = OBS.no_hit_series(rows)
        _outcomes = round_outcomes(rows) if getattr(a, "reward_shaping", False) else {}
        for k, sg in enumerate(segs):
            n = sg["end"] - sg["start"] + 1
            if n < a.min_seg:
                continue
            i0 = sg["start"]
            r0 = rows[i0]
            aid = sg["aid"]
            # 一局 3v3 每回合换人：身份取本段所在行的 ninja（采集器换人重建时会更新），
            # 旧语料没有逐拍身份则退回 meta 的首回合身份/CD 指纹。
            _resid = NI.self_id_from_row(r0) or _meta_resid
            _nid = str(_resid) if _resid else _meta_nid
            if a.only_ninja and str(a.only_ninja) not in (_nid, str(_resid), str(_fp)):
                continue
            if not _resid and not _fp:
                stat["no_ninja"] += 1
            act = None
            # ---- 技能类 ----
            if aid in AID_ACT:
                act = AID_ACT[aid]
            # ---- 受击/倒地 ----
            elif aid in AID_HURT:
                if a.drop_hurt:
                    stat["hurt"] += 1
                    continue
                act = 8
            # ---- 走位/静止：用 pos 差分反推 ----
            elif aid in AID_FREE:
                d = 0.0
                if i0 + 1 < len(rows) and rows[i0 + 1].get("rd") == sg["rd"]:
                    p0 = (rows[i0].get("pos") or [None])[0]
                    p1 = (rows[i0 + 1].get("pos") or [None])[0]
                    if p0 and p1 and len(p0) >= 2 and len(p1) >= 2:
                        d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                if d <= MOVE_EPS:
                    act = 8
                else:
                    act = _q8(p1[0] - p0[0], p1[1] - p0[1])
            else:
                continue

            if _bad is not None and i0 in _bad:
                stat["badrow"] = stat.get("badrow", 0) + 1
                continue

            v, okpos = obs_at(rows, i0, a.obs, nh=_nh)
            if not okpos:
                stat["no_pos"] += 1
            S.append(v.astype(np.float32))
            A.append(int(act))
            RD.append(sg["rd"])
            RKEY.append("%s#rd%s" % (base, sg["rd"]))
            _out = _outcomes.get(sg["rd"], 0.0)
            _ha = hurt_after(rows, i0, sg["rd"]) if getattr(a, "reward_shaping", False) else 0.0
            OUTCOME.append(_out)
            HURT_AFTER.append(_ha)
            REW.append((HURT_BONUS * _ha) if getattr(a, "reward_shaping", False) else 0.0)
            DONE.append(0.0)
            # ★ 分组必须是「文件#回合」，不是「文件#回合#段」——后者等于每个样本
            #   一个独立 group，train_bc_num.split_by_group 会把 val 切成单样本，
            #   平衡准确率直接变成 0/1 噪声。段号只用于去重，不参与分组。
            G.append("%s#rd%s" % (base, sg["rd"]))
            N.append(_nid)
            RID.append(_resid if NI.is_real_resid(_resid) else None)
            RS.append(r0.get("scroll_sid") or [0, 0])
            RM.append(r0.get("summon_sid") or [0, 0])
            AHF.append(AH.from_rows(rows, i0, dim=(AH.ACTION_DIM_HARD if getattr(a, "hard_obs", False) else None)))
            if a.seq_frames > 0:
                K = int(a.seq_frames); FD = 55; sq = np.zeros((K, FD), dtype=np.float32)
                for kk in range(K):
                    j = i0 - K + kk
                    if j < 0 or rows[j].get("rd") != sg["rd"]:
                        continue
                    try:
                        vv, _ok = obs_at(rows, j, min(a.obs, 35), nh=_nh)
                        sq[kk, :len(vv)] = vv[:FD]
                        aa = rows[j].get("aid") or [0, 0]
                        sq[kk, 35 + AH.cls_of(aa[0] if aa else 0)] = 1.0
                        sq[kk, 45 + AH.cls_of(aa[1] if aa and len(aa) > 1 else 0)] = 1.0
                    except Exception:
                        pass
                SEQ.append(sq)
            per_ninja[_nid] = per_ninja.get(_nid, 0) + 1
            stat["kept"] += 1

    if not S:
        raise SystemExit("0 个样本")

    S = np.asarray(S, np.float32)
    ninja_vocab = []
    if a.use_ninja:
        ninja_vocab = NI.build_vocab(RID)
        F = np.stack([NI.encode(x, ninja_vocab) for x in RID]).astype(np.float32)
        S = np.concatenate([S, F], axis=1)
        known_n = int(sum(1 for x in RID if x is not None and str(x) in ninja_vocab))
        print("[ninja_id] 词表 %d 个真实 resID %s；UNK 槽 1 维；已知样本 %d / 未知(旧指纹/空) %d"
              % (len(ninja_vocab), ninja_vocab, known_n, len(RID) - known_n))
    scroll_vocab, summon_vocab = [], []
    if a.use_items:
        scroll_vocab = II.build_vocab(RS)
        summon_vocab = II.build_vocab(RM)
        FB = np.stack([II.block_from_sids(RS[i], RM[i], scroll_vocab, summon_vocab)
                       for i in range(len(RS))]).astype(np.float32)
        S = np.concatenate([S, FB], axis=1)
        known_sc = sum(1 for x in RS if x and str(x[0])[:5] in scroll_vocab)
        known_sm = sum(1 for x in RM if x and str(x[0])[:5] in summon_vocab)
        print("[items] scroll_vocab=%d %s  summon_vocab=%d %s  block=%d 已知样本 scroll=%d summon=%d"
              % (len(scroll_vocab), scroll_vocab, len(summon_vocab), summon_vocab,
                 II.feat_dim(scroll_vocab, summon_vocab), known_sc, known_sm))
    if a.use_actions:
        AF = np.stack(AHF).astype(np.float32)
        S = np.concatenate([S, AF], axis=1)
        save_action_dim = AH.ACTION_DIM_HARD if getattr(a, "hard_obs", False) else AH.ACTION_DIM
        print("[actions] block=%d（30 动作历史 + 26 对手资源/状态）" % save_action_dim)
    else:
        save_action_dim = 0
    if a.seq_frames > 0:
        save_kw_seq = np.stack(SEQ).astype(np.float32)
        print("[seq] seq_states %s (K=%d, dim=55)" % (str(save_kw_seq.shape), a.seq_frames))
    else:
        save_kw_seq = None
    A = np.asarray(A, np.int64)
    n = len(A)
    U = np.ones(n, np.bool_)
    R = np.zeros(n, np.float32)
    D = np.zeros(n, np.float32)
    OUT = np.asarray(OUTCOME, np.float32)
    HA = np.asarray(HURT_AFTER, np.float32)
    if getattr(a, "reward_shaping", False):
        R = np.asarray(REW, np.float32)
        D = np.asarray(DONE, np.float32)
        # 回合结局：每个回合最后一个样本记 done=1，并把 ±OUTCOME_REWARD 记到该样本；
        # 其余样本只留受击 shaping（HURT_BONUS）。这样 discount 回传时胜负只由末样本带入。
        last = {}
        for idx, k in enumerate(RKEY):
            last[k] = idx
        for k, idx in last.items():
            D[idx] = 1.0
            R[idx] += OUTCOME_REWARD * OUT[idx]
        pos = int((OUT > 0).sum()); neg = int((OUT < 0).sum())
        print("[reward] shaped: 样本 %d；正回报样本 %d；负回报样本 %d；done=1(回合末) %d；outcome∈{+1,-1,0} 回合数 %d/%d/%d"
              % (len(R), int((R > 0).sum()), int((R < 0).sum()), int((D > 0).sum()),
                 int(sum(1 for k, idx in last.items() if OUT[idx] > 0)),
                 int(sum(1 for k, idx in last.items() if OUT[idx] < 0)),
                 int(sum(1 for k, idx in last.items() if OUT[idx] == 0))))
    S2 = S.copy()
    save_kw = dict(states=S, actions=A, rewards=R,
                   next_states=S2, dones=D, usable=U,
                   groups=np.asarray(G), ninjas=np.asarray(N),
                   base_dim=np.int64(a.obs),
                   round_outcomes=OUT, hurt_after=HA, round_keys=np.asarray(RKEY))
    if a.use_ninja:
        save_kw["ninja_vocab"] = np.asarray(ninja_vocab)
        save_kw["ninja_dim"] = np.int64(NI.feat_dim(ninja_vocab))
    if a.use_items:
        save_kw["scroll_vocab"] = np.asarray(scroll_vocab)
        save_kw["summon_vocab"] = np.asarray(summon_vocab)
        save_kw["scroll_feat_dim"] = np.int64(II.SCROLL_FEAT_DIM)
        save_kw["summon_feat_dim"] = np.int64(II.SUMMON_FEAT_DIM)
        save_kw["extra_dim"] = np.int64(II.feat_dim(scroll_vocab, summon_vocab))
    if a.use_actions:
        save_kw["action_feat_dim"] = np.int64(save_action_dim)
    if save_kw_seq is not None:
        save_kw["seq_states"] = save_kw_seq
        save_kw["seq_frames"] = np.int64(a.seq_frames)
    np.savez_compressed(a.out, **save_kw)
    if a.stat_ninja:
        print("\n[忍者分布] 共 %d 组" % len(per_ninja))
        for k in sorted(per_ninja, key=lambda x: -per_ninja[x]):
            nm = ninja_name(k) or ""
            nfile = len(set(g.split("#")[0] for g, nn in zip(G, N) if nn == k))
            print("  %-14s %-12s %5d 样本  %2d 文件%s"
                  % (k, nm, per_ninja[k], nfile,
                     "   ← 单忍者可训" if per_ninja[k] >= 300 else ""))
    hist = {}
    for x in A.tolist():
        hist[x] = hist.get(x, 0) + 1
    base_acc = max(hist.values()) / float(n)
    print("[live2npz] 文件 %d  原始行 %d  段 %d  产出样本 %d（丢受击 %d / 缺坐标 %d / 垃圾局 %d / 坏帧样本 %d）"
          % (len(files), stat["rows"], stat["segs"], n, stat["hurt"], stat["no_pos"], stat.get("garbage", 0), stat.get("badrow", 0)))
    print("[live2npz] 状态宽度 %d 维（--obs %d%s）"
          % (S.shape[1], a.obs, " + ninja_id %d" % NI.feat_dim(ninja_vocab) if a.use_ninja else ""))
    print("[live2npz] 分组 %d 个；动作分布 %s" % (len(set(G)), dict(sorted(hist.items()))))
    print("[live2npz] 多数类基线 acc = %.3f" % base_acc)
    print("[live2npz] 写出 %s" % a.out)


if __name__ == "__main__":
    main()
