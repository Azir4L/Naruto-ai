# -*- coding: utf-8 -*-
"""orb_gate.py —— 奥义类到底靠什么门控（CD 掩码漏掉的那 5 类）。

背景：prog/mask_matrix.py 里掩码只覆盖 10 个 CD 跟踪招（idx24..33），
      但 AID 22/23/24（ult_a/b/c）与 25/26（c1La/c3La）不在 CD 表里，
      它们靠**奥义点（orbs）**门控。于是 _v18nf_s0.pt 在真 CD 集上塌陷时，
      质量全流进了这几类：ult_a 预测 342 次 / 标签只有 4 次，ult_b 481 / 9。

本脚本做两件事：
  1) 从标签自己反推每类的奥义点需求（不发明数字）：对每个 class c，
     取标签为 c 的样本的 orbs 最小值与分位数。
  2) 加「orbs >= 需求」到掩码里，重跑矩阵，看塌陷是否真被堵住。

orbs 取值：obs[3] = orbs / 4.0（`runtime/obs_contract.py` 的 `to_num32`，
           `train/_chk_orbs2.py` 实测 obs[3]*4 == log orbs，3317/3334）。
"""
import os
import sys
import collections
import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
from bc_actor import BCActor                      # noqa: E402
from obs_contract import CD_SKILLS, I_CD_BASE     # noqa: E402

AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
       22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}
CD_MAP = {nm: I_CD_BASE + k for k, nm in enumerate(CD_SKILLS)}
A2CD = {a: CD_MAP[nm] for a, nm in AID.items() if nm in CD_MAP}
ORB_IDX = 3
MOVE_IDX = list(range(0, 9))


def orbs_of(S):
    return np.rint(S[:, ORB_IDX] * 4.0).astype(np.int32)


def macro(A, P):
    rs = []
    for c in sorted(set(A.tolist())):
        m = (A == c)
        if m.sum():
            rs.append(float((P[m] == c).mean()))
    return float(np.mean(rs)) if rs else 0.0


def derive_orb_need(S, A):
    """从标签反推每类奥义点需求：标签出现时的 orbs 最小值 + p05。"""
    ob = orbs_of(S)
    print("\n--- 从标签反推 orbs 需求（obs[3]*4）---")
    print("  %-8s %5s %5s %5s %6s   实际出现时的 orbs 分布" % ("class", "n", "min", "p05", "med"))
    need = {}
    for a, nm in sorted(AID.items()):
        m = (A == a)
        if m.sum() < 3:
            continue
        v = ob[m]
        mn, p05, md = int(v.min()), int(np.percentile(v, 5)), int(np.median(v))
        hist = collections.Counter(v.tolist()).most_common(5)
        print("  %-8s %5d %5d %5d %6d   %s" % (nm, int(m.sum()), mn, p05, md, hist))
        if nm in CD_MAP:
            continue                    # CD 招不看 orbs
        need[a] = max(1, mn)            # 观测到的最小可出点当需求
    print("\n  -> 推导出的 orbs 需求: %s"
          % {AID[a]: n for a, n in sorted(need.items())})
    return need


def allow_of(obs, orb_need, use_orb):
    allow = set(MOVE_IDX)
    for k, nm in enumerate(CD_SKILLS):
        if obs[24 + k] >= 0.5:
            for a, nm2 in AID.items():
                if nm2 == nm:
                    allow.add(a)
    ob = int(round(float(obs[ORB_IDX]) * 4.0))
    for a, nm2 in AID.items():
        if a in CD_MAP.values():
            continue
        if nm2 in CD_MAP:
            continue
        if use_orb and a in orb_need and ob >= orb_need[a]:
            allow.add(a)
        if not use_orb and a not in orb_need:
            allow.add(a)            # 旧口径：非 CD 招一律合法
    return allow


def run(S, A, orb_need, n_cls, tag):
    out = {}
    for name, use_orb in (("base", None), ("mask_cd", False), ("mask_cd_orb", True)):
        if name == "base":
            pred = P.argmax(1)
        else:
            pred = P.argmax(1).copy()
            for i in range(len(S)):
                al = allow_of(S[i], orb_need, use_orb)
                sub = np.full(n_cls, -1e9, np.float32)
                for k in al:
                    if k < n_cls:
                        sub[k] = P[i, k]
                if sub.max() > -1e8:
                    pred[i] = int(sub.argmax())
        out[name] = pred

    def atk(pd):
        return 100.0 * np.mean([int(x) in AID for x in pd])

    print("\n  --- %s ---" % tag)
    print("    真实: 出招率 %.1f%%  奥义类 %.1f%%" % (atk(A), 100.0 * np.mean(
        [int(x) in (22, 23, 24, 25, 26) for x in A])))
    for name in ("base", "mask_cd", "mask_cd_orb"):
        pd = out[name]
        c = collections.Counter(pd.tolist())
        ult = sum(v for k, v in c.items() if k in (22, 23, 24, 25, 26))
        print("    %-11s top1 %.4f  macro %.4f  出招 %5.1f%%  奥义类 %5d (%.1f%%)"
              % (name, float((pd == A).mean()), macro(A, pd), atk(pd), ult,
                 100.0 * ult / len(pd)))
    return out


P = None
if __name__ == "__main__":
    data = [("真 CD（realcd 两批）", "data/bc_atk_v19rcd2.npz"),
            ("无尽火力（v18nf）", "data/bc_atk_v18nf.npz")]
    ckpts = ["ckpt/_v18nf_s0.pt", "ckpt/_v19rcd_s0.pt"]

    for ck in ckpts:
        cp = os.path.join(ROOT, ck)
        if not os.path.exists(cp):
            continue
        bc = BCActor(ckpt=cp, verbose=False)
        if not bc.ok:
            print("[skip] %s 载入失败" % ck)
            continue
        print("\n" + "=" * 76)
        print("权重 %s  in_dim=%d n_cls=%d" % (os.path.basename(ck), bc.in_dim, bc.n_cls))
        for tag, f in data:
            p = os.path.join(ROOT, f)
            if not os.path.exists(p):
                continue
            z = np.load(p, allow_pickle=True)
            S = z["states"].astype(np.float32)
            A = z["actions"].astype(np.int64)
            if S.shape[1] != bc.in_dim:
                print("  [skip] %s 维度 %d != %d" % (tag, S.shape[1], bc.in_dim))
                continue
            with torch.no_grad():
                lg, _ = bc.net(torch.from_numpy(S))
                P = torch.softmax(lg, 1).numpy()
            orb_need = derive_orb_need(S, A)
            run(S, A, orb_need, bc.n_cls, tag)
