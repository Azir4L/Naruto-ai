# -*- coding: utf-8 -*-
"""_r1 -- 用「留出文件」做一次更严格的泛化检查（train 早期批次 / test 末期批次）。"""
import numpy as np, torch, sys, os, collections
sys.path.insert(0, "train")
import train_bc_num as T

z = np.load("data/bc_atk_1108_obs42.npz", allow_pickle=True)
S = z["states"].astype(np.float32)
A = z["actions"].astype(np.int64)
G = np.array([str(g) for g in (z["groups"] if "groups" in z.files else z["files"])])
print("samples", len(A), "groups", len(set(G.tolist())))

def tag(g):
    # groups 形如 "teach-1108-143850-obs42a.jsonl#3"
    return g.split("teach-1108-")[-1][:6]

ts = sorted(set(tag(g) for g in G.tolist()))
print("time prefixes", ts)

# 按时间前缀切分：早期(<=14) 训练，晚期(>=14) 测试
early = np.array([tag(g) < "14" for g in G]) 
late = ~early
print("early", int(early.sum()), "late", int(late.sum()))
if early.sum() < 100 or late.sum() < 100:
    print("!! 样本太少，跳过")
    raise SystemExit

for name, tr, te in (("early->late", early, late), ("late->early", late, early)):
    classes = sorted(set(A[tr].tolist()))
    n_cls = max(max(classes) + 1, 27)
    net = T.PolicyNet(state_dim=S.shape[1], hidden=256, num_actions=n_cls)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    X = torch.from_numpy(S[tr]); Y = torch.from_numpy(A[tr])
    for ep in range(120):
        perm = torch.randperm(len(X))
        for i in range(0, len(X), 64):
            b = perm[i:i + 64]
            logits, _ = net(X[b])
            loss = torch.nn.functional.cross_entropy(logits, Y[b])
            opt.zero_grad(); loss.backward(); opt.step()
    net.eval()
    with torch.no_grad():
        pred = net(torch.from_numpy(S[te]))[0].argmax(1).numpy()
    y = A[te]
    acc = float((pred == y).mean())
    recs = []
    for c in sorted(set(y.tolist())):
        m = y == c
        recs.append(float((pred[m] == c).mean()))
    print("%-12s n_train=%-5d n_test=%-5d top1=%.3f balacc=%.3f classes_test=%d"
          % (name, int(tr.sum()), int(te.sum()), acc, sum(recs) / len(recs), len(set(y.tolist()))))
