# REWARD_ALIGN_LOG —— 奖励方案对齐日志

格式：一行一次对齐（见 docs/REWARD_ALIGN_1207.md §3.4）。改动前必须先写行，回滚=把上一行旧值写回。

| 日期 | 轮次 | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | 常量 diff | 语料批次 | 判据（改后 3 seed val_balacc） | 结论 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-07 | r0（首次） | A | A | A | A | A | A | 无（基线锁定） | 5 个 teach 批 3,392 帧（默认口径 216 / --keep-move 984） | 基线：train_bc_num 5 ep 单 seed val_balacc 0.5438（data/bc_all_g_obs34.npz） | 基线已锁；等用户勾选 |
