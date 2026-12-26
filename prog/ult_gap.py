# -*- coding: utf-8 -*-
"""ult_gap.py —— 真 CD 集上 _v18nf 的塌陷到底错在哪。

prog/mask_matrix.py 的 mask_cd（只放 CD 招 + 走位，把 5 个奥义/变式类全禁）
拿到 top1 0.4555，而 base 只有 0.2264。这提示：塌陷主体不是「CD 读不懂」，
而是「奥义类被大量误预测」。本脚本量化这一点，并查根因（无尽火力下 orbs）。

三个问题：
  Q1 预测的类别里，错的部分有多大比例是奥义类？
  Q2 v18nf 与 realcd 的 orbs 分布差多少？（无尽火力下 orbs 是否恒 4）
  Q3 只禁奥义类（不碰 CD 招）能拿回多少 top1？
"""
import os
import sys
import collections
import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
from bc_actor import BCActor                     # noqa: E402

AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
       22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}
ULT = (22, 23, 24, 25, 26)
CDS = (9, 10, 11, 12, 16, 17, 18, 19, 20, 21)
MOV = tuple(range(0, 9))
ORB_IDX = 3


def macro(A, P):
    rs = []
    for c in sorted(set(A.tolist())):
        m = (A == c)
        if m.sum():
            rs.append(float((P[m] == c).mean()))
    return float(np.mean(rs)) if rs else 0.0


def q_of(S, A, ck, tag, n_cls):
    bc = BCActor(ckpt=os.path.join(ROOT, ck), verbose=False)
    if not bc.ok:
        print("[skip] %s" % ck); return
    z = np.load(os.path.join(ROOT, tag), allow_pickle=True)
    S2 = z["states"].astype(np.float32)
    if S2.shape[1] != bc.in_dim:
        print("[skip] %s 维度不符" % tag); return
    with torch.no_grad():
        lg, _ = bc.net(torch.from_numpy(S2))
        P = torch.softmax(lg, 1).numpy()
    pd = P.argmax(1)

    print("\n" + "=" * 78)
    print("权重 %s  ←  数据集 %s  (n=%d)" % (os.path.basename(ck), os.path.basename(tag), len(A)))

    # Q1 误差分解
    wrong = (pd != A)
    nw = int(wrong.sum())
    print("\n[Q1] 误差分解（共错 %d / %d = %.1f%%）"
          % (nw, len(A), 100.0 * nw / len(A)))
    if nw:
        buckets = [("预测是奥义类", np.isin(pd, ULT)),
                   ("预测是 CD 招", np.isin(pd, CDS)),
                   ("预测是走位/静止", np.isin(pd, MOV))]
        for nm, m in buckets:
            k = int((wrong & m).sum())
            print("   %-14s %5d  占全部错误 %.1f%%  占全部样本 %.1f%%"
                  % (nm, k, 100.0 * k / nw, 100.0 * k / len(A)))
        print("   标签是奥义类的样本 %d（%.1f%%）"
              % (int(np.isin(A, ULT).sum()), 100.0 * np.isin(A, ULT).mean()))
        print("   预测是奥义类的样本 %d（%.1f%%）"
              % (int(np.isin(pd, ULT).sum()), 100.0 * np.isin(pd, ULT).mean()))

    # Q3 只禁奥义类
    sub = P.copy()
    sub[:, list(ULT)] = -1e9
    pd2 = sub.argmax(1)
    sub3 = P.copy()
    sub3[:, list(MOV)] = -1e9          # 反向对照：禁走位
    pd3 = sub3.argmax(1)
    print("\n[Q3] 只禁奥义类（不动 CD 招）")
    print("   base          top1 %.4f  macro %.4f" % (float((pd == A).mean()), macro(A, pd)))
    print("   禁奥义类      top1 %.4f  macro %.4f   (Δ %+.4f)"
          % (float((pd2 == A).mean()), macro(A, pd2),
             float((pd2 == A).mean()) - float((pd == A).mean())))
    print("   反向:禁走位   top1 %.4f  macro %.4f   (Δ %+.4f)"
          % (float((pd3 == A).mean()), macro(A, pd3),
             float((pd3 == A).mean()) - float((pd == A).mean())))

    # Q2 orbs 分布
    ob = np.rint(S[:, ORB_IDX] * 4.0).astype(np.int32)
    print("\n[Q2] orbs 分布（obs[3]*4）")
    print("   %s" % collections.Counter(ob.tolist()).most_common(6))
    print("   均值 %.2f  唯一值 %d  恒等? %s"
          % (ob.mean(), len(set(ob.tolist())), len(set(ob.tolist())) == 1))
    lab_ult_orb = ob[np.isin(A, ULT)]
    if len(lab_ult_orb):
        print("   标签为奥义类时的 orbs: %s" % collections.Counter(lab_ult_orb.tolist()).most_common(5))


def main():
    sets = [("真 CD（realcd 两批）", "data/bc_atk_v19rcd2.npz"),
            ("无尽火力（v18nf）", "data/bc_atk_v18nf.npz"),
            ("纯专家（v13pure）", "data/bc_atk_v13pure.npz")]
    for ck in ("ckpt/_v18nf_s0.pt", "ckpt/_v19rcd_s0.pt"):
        for tag, f in sets:
            p = os.path.join(ROOT, f)
            if not os.path.exists(p):
                continue
            z = np.load(p, allow_pickle=True)
            q_of(z["states"].astype(np.float32), z["actions"].astype(np.int64), ck, f, 27)


if __name__ == "__main__":
    main()
