# -*- coding: utf-8 -*-
"""mask4.py —— 把「禁奥义」与「CD 门控」彻底分开的 4 路对照。

为什么必须做：prog/mask_matrix.py 的 `mask` 分支只放行「10 个 CD 招 + 8 向走位」，
5 个奥义/变式类（22 ult_a / 23 ult_b / 24 ult_c / 25 c1La / 26 c3La）被**顺带禁掉**。
而 prog/ult_gap.py 显示：只禁奥义就能把 top1 从 0.2264 抬到 0.4518，
与完整 mask 的 0.4555 几乎相同 → **CD 门控的净贡献约 +0.004，不是 +0.23**。

4 路：
  base        裸 argmax
  ban_ult     只禁 22..26（CD 招不设限）
  cd_only     只做 CD 门控（奥义类不设限）
  ban_both    两者都做

另加 orbs 硬门（orbs>=4 才许奥义）作为第 5 路，用来验证「奥义轴」这个解释。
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
CD_A = tuple(sorted(A2CD))
ULT_A = (22, 23, 24, 25, 26)
MOVE_A = tuple(range(0, 9))
ORB_IDX = 3


def macro(A, P):
    rs = []
    for c in sorted(set(A.tolist())):
        m = (A == c)
        if m.sum():
            rs.append(float((P[m] == c).mean()))
    return float(np.mean(rs)) if rs else 0.0


def gate(P, A_ids, S, ban_ult, cd_gate, orbs_gate):
    n = P.shape[0]
    out = P.argmax(1).copy()
    sub = P.copy()
    if ban_ult:
        sub[:, list(ULT_A)] = -1e9
    if cd_gate or orbs_gate:
        for i in range(n):
            bad = set()
            if cd_gate:
                for a in CD_A:
                    if S[i, A2CD[a]] < 0.5:
                        bad.add(a)
            if orbs_gate:
                ob = int(round(float(S[i, ORB_IDX]) * 4.0))
                if ob < 4:
                    bad.update(ULT_A)
            for a in bad:
                sub[i, a] = -1e9
    m = sub.max(1) > -1e8
    out[m] = sub[m].argmax(1)
    return out, int((~m).sum())


def report(tag, A, pd):
    c = collections.Counter(pd.tolist())
    ult = sum(v for k, v in c.items() if k in ULT_A)
    cds = sum(v for k, v in c.items() if k in CD_A)
    print("    %-12s top1 %.4f  macro %.4f  出招 %5.1f%%  奥义 %5d(%5.1f%%)  CD招 %5d(%5.1f%%)"
          % (tag, float((pd == A).mean()), macro(A, pd),
             100.0 * np.mean([int(x) in AID for x in pd]),
             ult, 100.0 * ult / len(pd), cds, 100.0 * cds / len(pd)))


def main():
    sets = [("真CD realcd2", "data/bc_atk_v19rcd2.npz"),
            ("无尽 v18nf", "data/bc_atk_v18nf.npz"),
            ("纯专家 v13pure", "data/bc_atk_v13pure.npz")]
    for ck in ("ckpt/_v18nf_s0.pt", "ckpt/_v19rcd_s0.pt"):
        cp = os.path.join(ROOT, ck)
        if not os.path.exists(cp):
            continue
        bc = BCActor(ckpt=cp, verbose=False)
        if not bc.ok:
            continue
        print("\n" + "=" * 94)
        print("权重 %s" % os.path.basename(ck))
        for tag, f in sets:
            p = os.path.join(ROOT, f)
            if not os.path.exists(p):
                continue
            z = np.load(p, allow_pickle=True)
            S = z["states"].astype(np.float32)
            A = z["actions"].astype(np.int64)
            if S.shape[1] != bc.in_dim:
                continue
            with torch.no_grad():
                lg, _ = bc.net(torch.from_numpy(S))
                P = torch.softmax(lg, 1).numpy()
            print("\n  --- %s (n=%d) ---" % (tag, len(A)))
            ob = np.rint(S[:, ORB_IDX] * 4.0).astype(np.int32)
            print("    [数据] orbs==4 %.1f%%   标签奥义类 %.1f%%"
                  % (100.0 * np.mean(ob == 4), 100.0 * np.isin(A, ULT_A).mean()))
            report("真实", A, A)
            report("base", A, P.argmax(1))
            report("ban_ult", A, gate(P, None, S, True, False, False)[0])
            report("cd_only", A, gate(P, None, S, False, True, False)[0])
            report("ban_both", A, gate(P, None, S, True, True, False)[0])
            report("orbs硬门", A, gate(P, None, S, False, False, True)[0])
            report("cd+orbs", A, gate(P, None, S, True, True, True)[0])


if __name__ == "__main__":
    main()
