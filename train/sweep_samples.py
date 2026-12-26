"""样本量扫描：验证「数据越多，BC 越准」这条单调性。

═══════════════════════════════════════════════════════════════════════
为什么需要这个脚本（用户 goal ③ 的第 3 条要求）
═══════════════════════════════════════════════════════════════════════
训练会跑出各种数字，但「数字好看」和「数据有用」是两件事。
唯一能证明「我们采集链路真的在产出有效信号」的证据是：

    固定模型容量、固定评估集、只增加训练样本量 → 指标必须单调上升。

如果曲线是平的，说明数据已经饱和（再多也没用）；
如果曲线抖，说明噪声大于信号；
如果曲线下降，说明采集器在漂移。

这个脚本把同一份 npz 按比例切出训练子集（**评估集永远固定不变**），
依次训练同一套超参的网络，画出「样本量 → val_acc / 平衡acc / macroF1」表。

用法：
    py sweep_samples.py --npz ../data/bc_atk_v2.npz --fracs 0.25,0.5,0.75,1.0
    py sweep_samples.py --npz ../data/bc_atk_v2.npz --arch adapter   # 走官方主干
"""

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))


def load_npz(path):
    z = np.load(path, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = None
    if "groups" in z.files:
        G = np.asarray([str(x) for x in z["groups"]])
    elif "files" in z.files:
        G = np.asarray([str(x) for x in z["files"]])
    return S, A, G


def split(S, A, val_ratio=0.2, seed=7):
    """固定划分：先按种子打乱，切出固定的验证集，之后所有比例都从训练集里抽。

    ⚠ 关键：**验证集必须在抽子集之前切出来**。如果先按比例抽子集再切验证集，
    每次的验证集都不一样，曲线就没有可比性了。
    """
    n = len(A)
    rng = np.random.default_rng(seed)
    idx = rng.permutation(n)
    nval = max(1, int(n * val_ratio))
    vi, ti = idx[:nval], idx[nval:]
    return S[ti], A[ti], S[vi], A[vi]


def split_by_group(S, A, G, val_ratio=0.2, seed=7, key="group"):
    """按 `文件名#局号`（key=group）或 `文件名`（key=file）整组留出。

    ★ 2026-11-07 协议要求：验证集必须整组留出，否则相邻帧泄漏会让指标虚高
    （实测按帧切时 48.9% 的 val 样本能在 train 找到距离 <0.02 的近邻）。
    见 `docs/DATA_PROTOCOL.md` 第三条。
    """
    g = np.asarray([str(x) for x in G])
    if key == "file":
        g = np.asarray([str(x).split("#")[0] for x in g])
    uniq = sorted(set(g.tolist()))
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(uniq))
    n_va = max(1, int(round(len(uniq) * val_ratio)))
    va = set(uniq[i] for i in order[:n_va])
    m_va = np.isin(g, list(va))
    return S[~m_va], A[~m_va], S[m_va], A[m_va], (~m_va)


def train_simple(S, A, Sv, Av, hidden=128, epochs=120, lr=3e-3, seed=1, class_weights=False):
    """一个干净的小 MLP。

    `class_weights=False`（默认）：普通交叉熵 —— 与 val_acc 口径一致，
    适合看「原始准确率」随样本量的曲线。

    `class_weights=True`：与 `train_bc_num.py` 部署时的配方一致（逆频率加权），
    适合看「平衡 acc」随样本量的曲线 —— 这才是实际使用的模型。

    ★ 2026-11-07：必须两种都跑。只用不带权重的版本时，平衡 acc 会被
    「模型押多数类」压低，曲线形状与部署模型不一致。
    """
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    d = S.shape[1]
    K = int(max(A.max(), Av.max())) + 1
    net = nn.Sequential(nn.Linear(d, hidden), nn.ReLU(),
                        nn.Linear(hidden, hidden), nn.ReLU(),
                        nn.Linear(hidden, K))
    opt = torch.optim.Adam(net.parameters(), lr=lr)
    if class_weights:
        cnt = np.bincount(A, minlength=K).astype(np.float64)
        w = np.zeros(K, dtype=np.float32)
        nz = cnt > 0
        w[nz] = (cnt[nz].sum() / (nz.sum() * cnt[nz])).astype(np.float32)
        lossf = nn.CrossEntropyLoss(weight=torch.from_numpy(w))
    else:
        lossf = nn.CrossEntropyLoss()
    X = torch.from_numpy(S)
    Y = torch.from_numpy(A)
    for _ in range(epochs):
        net.train()
        opt.zero_grad()
        loss = lossf(net(X), Y)
        loss.backward()
        opt.step()
    net.eval()
    with torch.no_grad():
        pred = net(torch.from_numpy(Sv)).argmax(1).numpy()
    return pred, K


def macro_recall(y, p, K):
    rs = []
    for k in range(K):
        m = y == k
        if m.sum() == 0:
            continue
        rs.append(float((p[m] == k).mean()))
    return sum(rs) / max(1, len(rs)), rs


def macro_f1(y, p, K):
    fs = []
    for k in range(K):
        tp = int(((p == k) & (y == k)).sum())
        fp = int(((p == k) & (y != k)).sum())
        fn = int(((p != k) & (y == k)).sum())
        if tp + fp + fn == 0:
            continue
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        fs.append(0.0 if prec + rec == 0 else 2 * prec * rec / (prec + rec))
    return sum(fs) / max(1, len(fs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default=os.path.join(HERE, "..", "data", "bc_atk_v2.npz"))
    ap.add_argument("--fracs", default="0.25,0.5,0.75,1.0")
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--repeats", type=int, default=3,
                    help="每个比例重复几次取平均（子集抽样的随机性要摊掉）")
    ap.add_argument("--val-ratio", type=float, default=0.2)
    ap.add_argument("--split-key", default="group", choices=["group", "file", "frame"],
                    help="group=按文件名#局号整组留出（默认）；file=按文件留出（最严格）；"
                         "frame=旧的按帧随机切（仅对照，会泄漏）")
    ap.add_argument("--out", default=os.path.join(HERE, "ckpt", "sweep_samples.json"))
    a = ap.parse_args()

    S, A, G = load_npz(a.npz)
    if a.split_key == "frame" or G is None:
        if G is None and a.split_key != "frame":
            print("[sweep] ⚠ npz 无 groups 字段，退回按帧随机切（有泄漏，仅作对照）")
        S, A, Sv, Av = split(S, A, a.val_ratio)
        _tr_mask = None
    else:
        S, A, Sv, Av, _tr_mask = split_by_group(S, A, G, a.val_ratio, key=a.split_key)
    print("[sweep] %s" % os.path.basename(a.npz))
    print("[sweep] 切分 %s ；训练池 %d  验证集 %d（固定）  类别 %d"
          % (a.split_key, len(A), len(Av), int(max(A.max(), Av.max())) + 1))

    fracs = [float(x) for x in a.fracs.split(",")]
    rows = []
    for f in fracs:
        n = max(8, int(len(A) * f))
        accs, mrs, mf1s, waccs, wmrs = [], [], [], [], []
        for r in range(a.repeats):
            rng = np.random.default_rng(100 + r)
            pick = rng.choice(len(A), size=min(n, len(A)), replace=False)
            # 口径 A：普通交叉熵（与 val_acc 一致）
            pred, K = train_simple(S[pick], A[pick], Sv, Av,
                                   hidden=a.hidden, epochs=a.epochs, seed=r)
            accs.append(float((pred == Av).mean()))
            mr, _ = macro_recall(Av, pred, K)
            mrs.append(mr)
            mf1s.append(macro_f1(Av, pred, K))
            # 口径 B：类权重（与部署模型 train_bc_num.py 一致）→ 平衡 acc 才是主指标
            wpred, _ = train_simple(S[pick], A[pick], Sv, Av, hidden=a.hidden,
                                    epochs=a.epochs, seed=r, class_weights=True)
            waccs.append(float((wpred == Av).mean()))
            wmr, _ = macro_recall(Av, wpred, K)
            wmrs.append(wmr)
        row = {"frac": f, "n": n,
               "acc": round(float(np.mean(accs)), 4),
               "acc_std": round(float(np.std(accs)), 4),
               "macro_recall": round(float(np.mean(mrs)), 4),
               "macro_recall_std": round(float(np.std(mrs)), 4),
               "macro_f1": round(float(np.mean(mf1s)), 4),
               "w_acc": round(float(np.mean(waccs)), 4),
               "w_macro_recall": round(float(np.mean(wmrs)), 4),
               "w_macro_recall_std": round(float(np.std(wmrs)), 4)}
        rows.append(row)

    # 基线（与比例无关）
    K = int(max(A.max(), Av.max())) + 1
    major = int(np.bincount(A, minlength=K).argmax())
    base_acc = float((Av == major).mean())
    base_mr = 1.0 / K

    print("\n  样本量    val_acc(无权重)   平衡acc(无权重)      平衡acc(类权重=部署口径)   macroF1")
    print("  %-8s  %-15s  %-19s  %-24s  %s" % ("—", "(基线 %.3f)" % base_acc,
                                               "(基线 %.3f)" % base_mr,
                                               "(基线 %.3f)" % base_mr, ""))
    for r in rows:
        print("  %-8d  %.4f ±%.3f    %.4f ±%.4f      %.4f ±%.4f              %.4f"
              % (r["n"], r["acc"], r["acc_std"],
                 r["macro_recall"], r["macro_recall_std"],
                 r["w_macro_recall"], r["w_macro_recall_std"], r["macro_f1"]))

    def _judge(seq, stds, label):
        dips = [i for i in range(1, len(seq))
                if seq[i] < seq[i - 1] - max(0.02, stds[i])]
        print("\n[单调性/%s] 序列 %s" % (label, seq))
        print("[单调性/%s] 明显倒退的台阶（超过 max(2%%, σ)）: %s"
              % (label, dips if dips else "无"))
        if not dips and len(seq) > 1 and seq[-1] > seq[0] + 0.02:
            print("[单调性/%s] ✅ 通过（样本越多越准，无倒退）" % label)
            return "pass"
        if not dips:
            print("[单调性/%s] ⚠ 无倒退也无提升 —— 数据饱和或撞表示天花板" % label)
            return "saturated"
        print("[单调性/%s] ❌ 有倒退 —— 噪声大于信号或采集器在漂移" % label)
        return "fail"

    v1 = _judge([r["macro_recall"] for r in rows],
                [r["macro_recall_std"] for r in rows], "无权重")
    v2 = _judge([r["w_macro_recall"] for r in rows],
                [r["w_macro_recall_std"] for r in rows], "类权重")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump({"npz": os.path.basename(a.npz), "split_key": a.split_key,
               "baseline_acc": base_acc, "baseline_macro_recall": base_mr,
               "verdict_unweighted": v1, "verdict_weighted": v2,
               "rows": rows},
              open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("\n[save] %s" % a.out)


if __name__ == "__main__":
    main()
