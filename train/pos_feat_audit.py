"""站位类观测维度的离线增量审计（不碰设备，纯读 .cap/*.jsonl）。

动机（2026-11-08，来自 B 站《火影全基础系统教学》BV1W7Hh6mEJh）：

  1. **中场**（视频 106:07）：「站中场的时候，对面的所有行动都尽收眼底，
     对方的活动空间就压缩到最小」。这是「很专业的战斗意识」。
  2. **板边/墙角**（视频 102:38）：「墙角的优势是对方大概率被你打到；
     **劣势**是对方聪明的话会站在你唯一能动的方向上，你的活动范围只剩一小块」。
  3. **对手在墙角** = 我能压制的状态，与「对手在中场」是两回事。

而 `runtime/obs_contract.py` 的 34 维里只有「我在哪」「对手在哪」「距离」
「我指向对手的相对方向」——**没有任何一维表达「我在场地的什么位置」**。
同一个 (dist=1.5, CD 全好) 在「双方都在中场」和「我在墙角、对手在中场」
是两种完全不同的局面，标签却一样。这与此前 Bug 14 / 34 / `want` 是同一病根。

本脚本做的事：从 `loc` 算出 6 个纯几何维度，用**同一切分 + 同一条 kNN**
测它们对标签一致率的增量。判据沿用 docs/DATA_PROTOCOL.md：
  · 切分只按文件留出（最严格）
  · 多 seed，Δ 必须超过 2σ 才算真信号

用法：
  py -u train/pos_feat_audit.py --glob "../.cap/teach-1107-*.jsonl"
  py -u train/pos_feat_audit.py --glob "../.cap/teach-*.jsonl" --seeds 0,1,2,3,4 --ks 1,5
"""
import argparse
import glob
import io
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from ceiling import knn_predict, macro_recall  # noqa: E402

SQ2 = math.sqrt(2.0)

# 场地边界的**实测分布**（2026-11-08，124,458 帧 `.cap/teach-1107-*.jsonl`）：
#   self_u  min -9.871  p1 -7.741  p50 -0.102  p99 +7.742  max +12.485
#   self_v  min -3.889  p1 -3.859  p50 -1.136  p99 +0.818  max +3.457
#   opp_u   min -8.534  p1 -8.022  p50 -0.270  p99 +7.946  max +8.537
#   opp_v   min -3.875  p1 -3.087  p50 -0.698  p99 +2.185  max +3.673
#
# ★ 这里推翻 `runtime/field_bounds.py` 的 `V_MIN=-3.873 V_MAX=-1.097`：
#   那是一局训练场（我方 y==z）的测量结果，v = (y+z)/√2 = √2·y ∈ [-3.9,-1.0]。
#   但真实日志里 self_v 的 p99 到 **+0.818**、max **+3.457** —— 因为
#   ①浮空/跳跃时 y≠z；②对手的 y/z 语义本来就与我方不同（y 是离地高度、
#   z 是纵深），所以 `opp_v` 混合了高度与纵深，p99 到 +2.185。
#   → 用单一固定区间归一化会让 `*_vmid` 大面积越界（首版 max 3.8/4.2 就是这个）。
#
# 修法：**边界从训练集文件稳健估计**（p1/p99），验证集不外泄。
U_MIN, U_MAX = -7.737, 7.743          # 兜底常量（field_bounds 的 x 轴仍然可信）
V_MIN, V_MAX = -3.873, -1.097


def bounds_from(GEO):
    """从一组 4 列原始几何量估 u/v 的 p1/p99。GEO 是 (N,4) 的 [me_u, me_v, th_u, th_v]。

    ★ 只用**该 seed 的训练行**估，验证行不参与 —— 否则边界里含未来信息。
    """
    if len(GEO) == 0:
        return U_MIN, U_MAX, V_MIN, V_MAX
    au = np.concatenate([GEO[:, 0], GEO[:, 2]])
    av = np.concatenate([GEO[:, 1], GEO[:, 3]])
    return (float(np.percentile(au, 1)), float(np.percentile(au, 99)),
            float(np.percentile(av, 1)), float(np.percentile(av, 99)))
U_SPAN = U_MAX - U_MIN
V_SPAN = V_MAX - V_MIN
U_MID = 0.5 * (U_MIN + U_MAX)
V_MID = 0.5 * (V_MIN + V_MAX)

# 与 build_bc_atk.py 同口径
ATK_LO, ATK_HI, ATK_SKIP = 9, 21, 15


def uv(p):
    """(x, y, z) → (u, v)。u = x（横向），v = (y+z)/√2（水平行进）。"""
    return float(p[0]), float(p[1] + p[2]) / SQ2


def raw_geo(me, them):
    """原始几何量（未归一化）：[me_u, me_v, th_u, th_v]。归一化按 seed 的训练文件做。"""
    mu, mv = uv(me)
    tu, tv = uv(them)
    return [mu, mv, tu, tv]


def feats(g, B):
    """4 个原始量 + 边界 → 6 个 [-1,1] 维度。

    g = [me_u, me_v, th_u, th_v]；B = (umin, umax, vmin, vmax)。
    """
    mu, mv, tu, tv = g
    umin, umax, vmin, vmax = B
    u_span = max(1e-6, umax - umin)
    v_span = max(1e-6, vmax - vmin)
    u_mid = 0.5 * (umin + umax)
    v_mid = 0.5 * (vmin + vmax)

    def wall(u):
        # 离最近 x 墙的距离，0=贴墙，1=正中；超界（浮空/出界）钳到 [0,1.5]
        return min(1.5, min(abs(u - umin), abs(umax - u)) / (0.5 * u_span))

    self_wall = wall(mu)
    opp_wall = wall(tu)
    self_vmid = abs(mv - v_mid) / (0.5 * v_span)
    opp_vmid = abs(tv - v_mid) / (0.5 * v_span)
    press = (1.0 - min(1.0, opp_wall)) - (1.0 - min(1.0, self_wall))
    rel_u = max(-1.0, min(1.0, (tu - mu) / (0.5 * u_span)))

    return [self_wall, opp_wall, self_vmid, opp_vmid, press, rel_u]


FEAT_NAMES = ["self_wall", "opp_wall", "self_vmid", "opp_vmid", "press", "rel_u"]


def build(files, dim=34, only_attack=True):
    X, Y, G = [], [], []
    n_no_loc = 0
    for f in files:
        base = os.path.basename(f)
        with io.open(f, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                a = int(r.get("action", -1))
                if a < 0:
                    continue
                if only_attack and not (ATK_LO <= a <= ATK_HI and a != ATK_SKIP):
                    continue
                o = r.get("obs34") if dim == 34 else r.get("obs")
                if not o or len(o) != dim:
                    continue
                loc = r.get("loc") or {}
                me, them = loc.get("self"), loc.get("opp")
                if not me or not them or len(me) != 3 or len(them) != 3:
                    n_no_loc += 1
                    continue
                if not all(np.isfinite(me)) or not all(np.isfinite(them)):
                    n_no_loc += 1
                    continue
                X.append([float(v) for v in o])
                Y.append(a)
                G.append(base)
    return (np.asarray(X, dtype=np.float32), np.asarray(Y, dtype=np.int64),
            np.asarray(G), n_no_loc)


def build_geo(files, dim=34, only_attack=True):
    """与 build() 同序地抽 4 个原始几何量（未归一化）。"""
    F = []
    for f in files:
        with io.open(f, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                a = int(r.get("action", -1))
                if a < 0:
                    continue
                if only_attack and not (ATK_LO <= a <= ATK_HI and a != ATK_SKIP):
                    continue
                o = r.get("obs34") if dim == 34 else r.get("obs")
                if not o or len(o) != dim:
                    continue
                loc = r.get("loc") or {}
                me, them = loc.get("self"), loc.get("opp")
                if not me or not them or len(me) != 3 or len(them) != 3:
                    continue
                if not all(np.isfinite(me)) or not all(np.isfinite(them)):
                    continue
                F.append(raw_geo(me, them))
    return np.asarray(F, dtype=np.float32)


def split_files(groups, seed=0, holdout=0.34):
    files = np.asarray(sorted(set(groups.tolist())))
    rng = np.random.RandomState(seed)
    idx = rng.permutation(len(files))
    nva = max(1, int(round(len(files) * holdout)))
    va_f = set(files[idx[:nva]].tolist())
    va = np.array([g in va_f for g in groups.tolist()])
    return (~va), va


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="../.cap/teach-*.jsonl")
    ap.add_argument("--dim", type=int, default=34, choices=[24, 34])
    ap.add_argument("--all-frames", action="store_true",
                    help="不过滤移动帧（默认只留 9..21 排除 15）")
    ap.add_argument("--seeds", default="0,1,2,3,4")
    ap.add_argument("--ks", default="1,5")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    files = sorted(glob.glob(a.glob))
    files = [f for f in files if not f.endswith("-reattr.jsonl")]
    print("[pos] 文件 %d 个" % len(files))

    S, A, G, n_no_loc = build(files, a.dim, not a.all_frames)
    GEO = build_geo(files, a.dim, not a.all_frames)
    if len(S) == 0:
        print("[pos] 没有样本")
        return 1
    if len(GEO) != len(S):
        print("[pos] 几何行数不一致 %d vs %d → 中止" % (len(GEO), len(S)))
        return 2

    cls, cnt = np.unique(A, return_counts=True)
    base = cnt.max() / float(len(A))
    print("[pos] 样本 %d / 类 %d / 多数类基线 %.4f / 缺 loc 跳过 %d"
          % (len(S), len(cls), base, n_no_loc))
    print("[pos] 4 个原始量的分布（u/v，未归一化）：")
    for i, nm in enumerate(["self_u", "self_v", "opp_u", "opp_v"]):
        col = GEO[:, i]
        print("   %-8s min %+7.3f  p1 %+7.3f  p50 %+7.3f  p99 %+7.3f  max %+7.3f"
              % (nm, col.min(), np.percentile(col, 1), np.median(col),
                 np.percentile(col, 99), col.max()))
    B0 = bounds_from(GEO)
    print("[pos] 全量估的边界 u [%+.3f, %+.3f]  v [%+.3f, %+.3f]  （实际按 seed 只从训练文件估）"
          % B0)
    E0 = np.asarray([feats(g, B0) for g in GEO], dtype=np.float32)
    print("[pos] 6 个归一化维（用全量边界，仅供看分布）：")
    for i, nm in enumerate(FEAT_NAMES):
        col = E0[:, i]
        print("   %-10s min %+.3f  p50 %+.3f  max %+.3f  std %.3f"
              % (nm, col.min(), np.median(col), col.max(), col.std()))

    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    ks = [int(x) for x in a.ks.split(",") if x.strip()]

    sets = [("obs%d" % a.dim, None), ("obs%d+pos6" % a.dim, "+pos6")]
    res = {}
    for k in ks:
        print("\n=== k=%d ===" % k)
        print("%-14s %-21s %-21s %s" % ("特征", "top1 mean±std", "平衡acc mean±std", "逐 seed Δ(平衡acc)"))
        per = {nm: [] for nm, _ in sets}
        for nm, tag in sets:
            for sd in seeds:
                tr, va = split_files(G, sd)
                if tag is None:
                    M = S
                else:
                    # ★ 边界只从**该 seed 的训练文件**估，验证集不外泄
                    B = bounds_from(GEO[tr])
                    E = np.asarray([feats(g, B) for g in GEO], dtype=np.float32)
                    M = np.hstack([S, E])
                pred = knn_predict(M[tr], A[tr], M[va], k)
                t1 = float((pred == A[va]).mean())
                mr, _, _ = macro_recall(A[va], pred)
                per[nm].append((t1, mr))
        ref = np.array([x[1] for x in per[sets[0][0]]])
        for nm, _ in sets:
            arr = np.array(per[nm])
            d = arr[:, 1] - ref
            print("%-14s %.4f±%.4f     %.4f±%.4f     %s"
                  % (nm, arr[:, 0].mean(), arr[:, 0].std(),
                     arr[:, 1].mean(), arr[:, 1].std(),
                     " ".join("%+.3f" % v for v in d)))
        dd = np.array([x[1] for x in per[sets[1][0]]]) - ref
        pooled = math.sqrt((np.var(ref, ddof=1) + np.var([x[1] for x in per[sets[1][0]]], ddof=1)) / 2.0)
        thr = 2.0 * pooled / math.sqrt(len(seeds))
        print("Δ = %+.4f ± %.4f   pooled σ = %.4f   2σ/√n 阈值 %.4f  → %s"
              % (dd.mean(), dd.std(ddof=1) if len(dd) > 1 else 0.0, pooled, thr,
                 "真信号" if abs(dd.mean()) > thr else "落在噪声内（无法区分）"))
        res["k%d" % k] = {"delta": float(dd.mean()),
                          "thr": float(thr),
                          "sig": bool(abs(dd.mean()) > thr)}

    if a.json:
        with io.open(a.json, "w", encoding="utf-8") as f:
            f.write(json.dumps(res, ensure_ascii=False, indent=1))
        print("\n[pos] ->", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
