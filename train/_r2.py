# -*- coding: utf-8 -*-
"""_r2 -- 时间留出下逐类 recall + 训练/测试类别分布，判断 BC 到底学到了什么。"""
import numpy as np, torch, sys, collections
sys.path.insert(0, "train")
import train_bc_num as T

z = np.load("data/bc_atk_1108_obs42.npz", allow_pickle=True)
S = z["states"].astype(np.float32); A = z["actions"].astype(np.int64)
G = np.array([str(g) for g in (z["groups"] if "groups" in z.files else z["files"])])
def tag(g): return g.split("teach-1108-")[-1][:6]
early = np.array([tag(g) < "14" for g in G])

NAMES = {9:"attack",10:"skill1",11:"skill2",12:"skill3",16:"scroll",17:"c1a",18:"c1c2",
         19:"c2a",20:"c3c2",21:"c3a",22:"ult_a",23:"ult_b",24:"ult_c",25:"c1La",26:"c3La"}

def run(tr, te, epochs=120):
    classes = sorted(set(A[tr].tolist()))
    n_cls = max(max(classes) + 1, 27)
    net = T.PolicyNet(state_dim=S.shape[1], hidden=256, num_actions=n_cls)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    X = torch.from_numpy(S[tr]); Y = torch.from_numpy(A[tr])
    for ep in range(epochs):
        perm = torch.randperm(len(X))
        for i in range(0, len(X), 64):
            b = perm[i:i+64]
            logits, _ = net(X[b])
            loss = torch.nn.functional.cross_entropy(logits, Y[b])
            opt.zero_grad(); loss.backward(); opt.step()
    net.eval()
    with torch.no_grad():
        pred = net(torch.from_numpy(S[te]))[0].argmax(1).numpy()
    return pred

for name, tr, te in (("early->late", early, ~early), ("late->early", ~early, early)):
    pred = run(tr, te); y = A[te]
    print("===", name, "n_test", len(y))
    ctr = collections.Counter(A[tr].tolist()); cte = collections.Counter(y.tolist())
    rows = []
    for c in sorted(cte):
        m = y == c
        rows.append((c, NAMES.get(c, str(c)), int(m.sum()), int((pred[m] == c).sum()),
                     float((pred[m] == c).mean()), ctr.get(c, 0)))
    for c, nm, n, ok, r, nt in rows:
        flag = "" if nt else "   ← 训练集没见过"
        print("  %-3d %-7s test %-4d recall %.3f (train %-4d)%s" % (c, nm, n, r, nt, flag))
    print("  top1 %.3f  balacc %.3f" % (float((pred == y).mean()),
          sum(r for _, _, _, _, r, _ in rows) / len(rows)))
