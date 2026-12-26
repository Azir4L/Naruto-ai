# -*- coding: utf-8 -*-
"""把现有 ckpt 拿到真 CD 检验集上跑，看「CD 永远就绪」这个前提依赖有多深。

判据：
  A) 用 v18nf（无尽火力训练的 26 类权重）在 realcd 上直接预测 → top1 / macro
  B) 只看它的预测里「CD 未就绪的招」占多少 —— 若几乎为 0，说明它从不看 CD 位
  C) 掩码后的表现（官方 tflite 的 action_mask_* 是输入，这里做对照）

★★ 2026-11-13 修正（重要）：本文件原来手写 CDMAP={9:33,10:24,...}，与
   runtime/obs_contract.py:102 的 CD_SKILLS=("attack","skill1",…,"scroll") 错位一位
   （正确是 idx24=attack、idx25=skill1 … idx33=scroll）。
   用错表算出的「CD 未就绪 80.6%」是假数字，已作废；对比实测（prog/cd_maptest.py）：
     v19rcd2 A表 0/517=0.0%  B表 322/517=62.3%
     v18nf   A表 2/8783=0.0% B表 1685/8783=19.2%
     v13pure A表 0/4161=0.0% B表 1052/4161=25.3%
   → 专家永远不会在 CD 未就绪时出招，所以「标签招的未就绪率」是**表正确性的自检**，
     不是网络能力的度量。此处改为从 obs_contract 反查，杜绝手写。
"""
import numpy as np, torch, torch.nn.functional as F, os, sys, collections
sys.path.insert(0, os.path.abspath("."))
sys.path.insert(0, os.path.abspath("../runtime"))
from train_ppo import PolicyNet

try:
    from obs_contract import CD_SKILLS, I_CD_BASE
    CD_MAP = {nm: I_CD_BASE + k for k, nm in enumerate(CD_SKILLS)}
    CD_SRC = "obs_contract.CD_SKILLS"
except Exception as e:                       # 兜底：与 obs_contract 逐位一致
    CD_MAP = {nm: 24 + k for k, nm in enumerate(
        ("attack", "skill1", "skill2", "skill3", "c1a",
         "c1c2", "c2a", "c3c2", "c3a", "scroll"))}
    CD_SRC = "fallback (%s)" % e

AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
       22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}
# action id → CD 位
A2CD = {a: CD_MAP[nm] for a, nm in AID.items() if nm in CD_MAP}


def load_policy(ckpt):
    sd = torch.load(ckpt, map_location="cpu")
    ind = int(sd["trunk.0.weight"].shape[1])
    ncls = int(sd["pi.weight"].shape[0])
    net = PolicyNet(ind, ncls, hidden=int(sd["trunk.0.weight"].shape[0]))
    net.load_state_dict(sd); net.eval()
    return net, ind, ncls


def macro(A, P, ncls):
    rs = []
    for c in range(ncls):
        m = (A == c)
        if m.sum() == 0: continue
        rs.append(float((P[m] == c).mean()))
    return float(np.mean(rs)) if rs else 0.0


def run(ckpt, npz, tag):
    net, ind, ncls = load_policy(ckpt)
    z = np.load(npz); S = z["states"]; A = z["actions"]
    if S.shape[1] != ind:
        print("  %s: dim %d != ckpt %d，跳过" % (tag, S.shape[1], ind)); return
    with torch.no_grad():
        lg = net(torch.tensor(S, dtype=torch.float32))[0]
        P = lg.argmax(1).numpy()
    top1 = float((P == A).mean()); mac = macro(A, P, ncls)

    bad = tot = lab_bad = lab_tot = 0
    for i, p in enumerate(P):
        j = A2CD.get(int(p))
        if j is None: continue
        tot += 1
        if S[i, j] < 0.5: bad += 1
    for i, a in enumerate(A):
        j = A2CD.get(int(a))
        if j is None: continue
        lab_tot += 1
        if S[i, j] < 0.5: lab_bad += 1

    print("  %-22s top1=%.3f macro=%.3f" % (tag, top1, mac))
    print("     预测出招中CD未就绪 %d/%d=%.1f%%   标签(专家)自身未就绪 %d/%d=%.1f%%"
          % (bad, tot, 100.0 * bad / max(1, tot), lab_bad, lab_tot,
             100.0 * lab_bad / max(1, lab_tot)))
    print("     预测分布 top6: %s" % collections.Counter(P.tolist()).most_common(6))


print("[cd_map] 来源 %s" % CD_SRC)
print("         %s" % A2CD)
print("=== 检验集 realcd1（真 CD，2788 样本）===")
for c in ("../ckpt/_v18nf_s0.pt", "../ckpt/_v16nf_s0.pt", "../ckpt/_v15full_s0.pt"):
    if os.path.exists(c):
        run(c, "../data/bc_atk_v19rcd.npz", os.path.basename(c))
print("=== 对照：检验集 v18nf 自身（无尽火力）===")
for c in ("../ckpt/_v18nf_s0.pt",):
    if os.path.exists(c):
        run(c, "../data/bc_atk_v18nf.npz", os.path.basename(c))
