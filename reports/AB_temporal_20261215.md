# 时序结构 A/B：8 帧历史 + Conv1d 编码器（2026-12-15）

## 结论
8 seed 固定切分下，8 帧历史 Conv1d 结构相对当前 MLP 基线有正向点估计，但差异未过 2σ 判据（噪声内）；不替换生产模型（仍为 227 维 MLP，action_feat_dim=99）。

## 数据与特征
- 数据：`.tmp/ui_seqframe.npz`，由 `.cap/live/live-*.jsonl` 71 文件 / 139,273 行 / 10,205 段构建，8,878 样本 / 245 组 / 227 维 states。
- 序列：`seq_states` shape (8878, 8, 55)，每一帧 = 35 维状态 + 我方动作类别 one-hot 10 + 对手动作类别 one-hot 10；只取决策点 i0 之前 8 拍（i0-8..i0-1），不含当前标签。
- 固定切分 seed=20261215：val 37 组 / 1,188 样本，train 208 组。
- 基线：PolicyNet MLP（state 227→128→128→17）。
- 实验：TemporalNet = 状态 MLP 分支（227→128）+ Conv1d 序列分支（55→32→32，kernel=3，flatten 256→64）+ concat→128→17；相同训练超参（hidden128/50ep/batch64/类别权重 CE/AdamW+Cosine），8 seeds。
- 脚本/结果：`.tmp/_ab_temporal.py`、`.tmp/_ab_temporal.json`、`.tmp/_ab_temporal.log`；数据构建新增 `scripts/live_to_npz.py --seq-frames K`（默认 0，不影响生产）。

## 结果（8 seeds 均值±标准差）
| 模型 | acc | bal_acc |
|---|---:|---:|
| base MLP（227维） | 0.51956 ± 0.00803 | 0.43597 ± 0.01216 |
| temporal Conv1d（+8帧历史） | 0.53192 ± 0.00526 | 0.45222 ± 0.00637 |

- Δacc = +0.01237 ± 0.01266（2σ = 0.02532，噪声内；6/8 seeds 正向）
- Δbal = +0.01625 ± 0.01608（2σ = 0.03216，噪声内；5/8 seeds 正向）

## 处理
- 生产不替换：`data/ui_live35.npz`、`ckpt/ui_live35.pt` 保持 227 维 MLP（val_acc 0.4941 / val_balacc 0.4501）。
- `live_to_npz.py --seq-frames` 仅保留为实验入口，默认 0。
- 当前数据规模下，时序结构的增益仍被 seed 方差覆盖；下一步需要扩大跨忍者/跨局数据，或把图像/真实硬体状态加入输入后再评估序列模型。