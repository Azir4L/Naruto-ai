# -*- coding: utf-8 -*-
"""掩码矩阵：2 个权重 × 3 个数据集 × base/mask。

## 为什么要做这个

2026-11-13 发现两条互相矛盾的 CD 索引表：
  A) `runtime/obs_contract.py:102`  CD_SKILLS=("attack","skill1",…,"scroll") → idx24=attack
  B) `train/_chk_cd_reliance.py:38`  CDMAP={9:33,10:24,…} → idx24=skill1（整体错位一位）
A 表算出的「标签招 CD 未就绪」= 0.0%（v19rcd2 共 517 个出招拍），B 表 = 62.3%。
→ **A 表是对的**；第二十章里用 B 表算出来的 80.6% 是假数字。
（判定过程与第三层自检见 `prog/cd_maptest.py`、`prog/cd_takeover_check.py`。）

## 这个脚本回答的第二个问题

既然官方 tflite 把 `action_mask_fight [1,21]` 当**输入**，那给自家 BC 加一层
「只许在合法集里 argmax」的掩码，能不能救跨分布塌陷？

实测（见文档 20.11.4）：
- `_v18nf_s0.pt` 在真 CD 集上 top1 0.2264 → 0.4555（+0.2290），出招率 39.4% → 12.6%
  （真实 10.9%）—— **跨分布塌陷修好了一半**；
- 但在自己分布上 Δtop1 ≈ −0.001 —— 掩码不是精度手段，是合法性兜底；
- `_v19rcd_s0.pt`（真 CD 上训的）macro 反而 −0.1320，因为被禁的正是它学到的偏好。

## 掩码的定义（本脚本用的口径）

合法集 = 8 向移动 + 静止（idx 0..8）∪ 「CD 位 >= 0.5 的那些招对应的 action idx」。
奥义类不在 CD 表里，所以这个掩码**不会**禁奥义 —— 「禁奥义」是单独一路，
两者分开测的结果见 `prog/mask4.py`。

用法：`py -u prog/mask_matrix.py`
"""
import os
import sys

import numpy as np

AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
       22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
# ★ 索引必须从契约反查，不能再手抄 —— 手抄副本已经骗过一次
#   （把 0% 算成 80.6%，并让 docs 20.11 的因果解释建立在假数字上）。
from obs_contract import CD_SKILLS, I_CD_BASE   # noqa: E402

NAME_K = {nm: I_CD_BASE + k for k, nm in enumerate(CD_SKILLS)}
NAME_TO_IDX = {}
for _i, _nm in AID.items():
    NAME_TO_IDX.setdefault(_nm, []).append(_i)

MOVE_IDX = list(range(0, 9))     # 8 向 + 静止

# 距离分档（只用于打印，看跨分布塌陷是否与距离有关）
band = [0, 1.0, 1.6, 2.2, 3.0, 4.0, 5.2, 7.0, 1e9]


def allow_of(obs):
    """这个观测下允许的 action idx 集合（从 CD 就绪位推出）。"""
    allow = set(MOVE_IDX)
    for k, nm in enumerate(CD_SKILLS):
        if obs[I_CD_BASE + k] >= 0.5:
            allow.update(NAME_TO_IDX.get(nm, []))
    return allow


def macro(A, P):
    rs = []
    for c in sorted(set(A.tolist())):
        m = (A == c)
        if m.sum():
            rs.append(float((P[m] == c).mean()))
    return float(np.mean(rs)) if rs else 0.0


def evaluate(S, A, P, tag):
    pred_base = P.argmax(1)
    pred_mask = pred_base.copy()
    for i in range(len(S)):
        al = allow_of(S[i])
        sub = np.full(P.shape[1], -1e9, np.float32)
        for k in al:
            if k < P.shape[1]:
                sub[k] = P[i, k]
        if sub.max() > -1e8:
            pred_mask[i] = int(sub.argmax())

    def atk_rate(Pd):
        return float(np.mean([AID.get(int(x)) is not None for x in Pd])) * 100.0

    def cd_bad(Pd):
        bad = tot = 0
        for i, p in enumerate(Pd):
            nm = AID.get(int(p))
            j = NAME_K.get(nm) if nm else None
            if j is None:
                continue
            tot += 1
            if S[i, j] < 0.5:
                bad += 1
        return bad, tot

    b0, m0 = float((pred_base == A).mean()), macro(A, pred_base)
    b1, m1 = float((pred_mask == A).mean()), macro(A, pred_mask)
    (d0, t0), (d1, t1) = cd_bad(pred_base), cd_bad(pred_mask)
    chg = float((pred_base != pred_mask).mean()) * 100.0

    print("\n  --- %s ---" % tag)
    print("    %-6s top1 %.4f  macro %.4f  出招 %5.1f%%  预测招CD未就绪 %d/%d"
          % ("base", b0, m0, atk_rate(pred_base), d0, t0))
    print("    %-6s top1 %.4f  macro %.4f  出招 %5.1f%%  预测招CD未就绪 %d/%d"
          % ("mask", b1, m1, atk_rate(pred_mask), d1, t1))
    print("    Δtop1 %+.4f  Δmacro %+.4f  改动 %.1f%%   真实出招率 %.1f%%"
          % (b1 - b0, m1 - m0, chg, atk_rate(A)))
    return dict(tag=tag, base_top1=b0, mask_top1=b1, d_top1=b1 - b0,
                base_macro=m0, mask_macro=m1, d_macro=m1 - m0,
                base_atk=atk_rate(pred_base), mask_atk=atk_rate(pred_mask),
                true_atk=atk_rate(A), changed=chg)


def main():
    from bc_actor import BCActor
    import torch

    datasets = [("真 CD（realcd 合并）", "data/bc_atk_v19rcd2.npz"),
                ("无尽火力（v18nf）", "data/bc_atk_v18nf.npz"),
                ("纯专家（v13pure）", "data/bc_atk_v13pure.npz")]
    ckpts = ["ckpt/_v19rcd_s0.pt", "ckpt/_v18nf_s0.pt"]

    cache = {}
    for _tag, f in datasets:
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            d = np.load(p, allow_pickle=True)
            cache[f] = (d["states"].astype(np.float32),
                        d["actions"].astype(np.int64))

    rows = []
    for ck in ckpts:
        cp = os.path.join(ROOT, ck)
        if not os.path.exists(cp):
            continue
        bc = BCActor(ckpt=cp, verbose=False)
        if not bc.ok:
            continue
        print("\n" + "=" * 72)
        print("权重 %s   in_dim=%d n_cls=%d"
              % (os.path.basename(ck), bc.in_dim, bc.n_cls))
        for tag, f in datasets:
            if f not in cache:
                continue
            S, A = cache[f]
            if S.shape[1] != bc.in_dim:
                print("  [skip] %s 维度 %d != %d" % (tag, S.shape[1], bc.in_dim))
                continue
            with torch.no_grad():
                lg, _ = bc.net(torch.from_numpy(S))
                P = torch.softmax(lg, 1).numpy()
            r = evaluate(S, A, P, tag)
            r["ckpt"] = os.path.basename(ck)
            rows.append(r)

    print("\n" + "=" * 72)
    print("Δtop1 汇总：")
    print("  %-16s %-20s %8s %8s %9s %8s"
          % ("权重", "数据集", "base", "mask", "Δtop1", "改动%"))
    for r in rows:
        print("  %-16s %-20s %8.4f %8.4f %+9.4f %7.1f%%"
              % (r["ckpt"], r["tag"], r["base_top1"], r["mask_top1"],
                 r["d_top1"], r["changed"]))


if __name__ == "__main__":
    main()
