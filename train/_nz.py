# -*- coding: utf-8 -*-
"""三种数据集（v5/v6/v7）在同一 train_bc_num 协议下各 5 seed 的 val_balacc 分布。
   ★ 记录每个 seed 的「历史最高 val_balacc」（即 --best acc 会选中的那轮），
     而不是最后一行 —— 最后一行是 ep250，早已过拟合。
"""
import re, subprocess, sys, statistics
PY = sys.executable
def run(npz, seed, out):
    p = subprocess.run([PY, "-u", "train_bc_num.py", "--npz", npz, "--epochs", "250",
                        "--hidden", "256", "--cw", "none", "--best", "acc",
                        "--seed", str(seed), "--out", out],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    vals = [float(m) for m in re.findall(r"val_balacc=([\d.]+)", p.stdout or "")]
    best = max(vals) if vals else float("nan")
    tail = [l for l in (p.stdout or "").splitlines() if "完成" in l]
    va = re.search(r"val_acc=([\d.]+)", tail[-1]) if tail else None
    return best, (float(va.group(1)) if va else float("nan"))

for tag in ("v5", "v6", "v7"):
    npz = "../data/bc_atk_all_obs42_%s.npz" % tag
    bs, as_ = [], []
    for s in range(5):
        b, a = run(npz, s, "ckpt/_nz_%s_s%d.pt" % (tag, s))
        bs.append(b); as_.append(a)
    mu, sd = statistics.mean(bs), statistics.stdev(bs)
    amu = statistics.mean(as_)
    print("%s  balacc = %.4f +- %.4f   top1 = %.4f   seeds = %s"
          % (tag, mu, sd, amu, ", ".join("%.4f" % x for x in bs)), flush=True)
