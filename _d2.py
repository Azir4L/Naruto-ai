# -*- coding: utf-8 -*-
"""_d2 -- 在 docs/BC_TEMPORAL_HOLDOUT.md 追加 eval_bc --split-key time 的口径陷阱。"""
import io
P = "docs/BC_TEMPORAL_HOLDOUT.md"
s = io.open(P, encoding="utf-8").read()
add = """
## 陷阱：`eval_bc.py --split-key time` 不等于时间留出

已给 `train/eval_bc.py` 加了 `--split-key time`（按 `teach-YYYY-MMDD-HHMMSS` 的时间前缀切分，
`--time-cut 1108-14`）。但**它是「在给定切分上评估一个已经训好的 checkpoint」**：

```
cd train && py -u eval_bc.py --npz ../data/bc_atk_1108_obs42.npz \\
    --ckpt ckpt/bc_1108_obs42_v2.pt --split-key time --time-cut 1108-14
→ model 平衡acc 0.752   （c1La 0.714 / c3La 0.818 都「很好」）
```

这个 0.752 是**假的**：`bc_1108_obs42_v2.pt` 当初是用 67 组随机切分训的，训练集里
本来就含晚期批次 —— 现在拿晚期批次当验证集，等于在看训练集。它与时间留出的 0.500
差 0.25，与随机分组切分的 0.741 几乎相同，正好说明「checkpoint 看过这批数据」。

**要得到真实泛化数字，必须按同一时间切分重新训练**（`train/_r1.py` 就是这么做的：
`early->late` 0.500 / `late->early` 0.403）。

→ 结论：`--split-key time` 的用途是「**训练时也用 time 切分**，再用同一口径评估」。
想要一条命令拿到真数字，下一步应把 `_r1.py` 的「重训 + 前向」封成
`train_bc_num.py --split-key time` 的一个开关，而不是在评估脚本里换切分。
"""
s = s.rstrip() + "\n" + add
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("doc", len(s))
