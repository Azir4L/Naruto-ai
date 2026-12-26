# AB_kinematics_20261215 —— 16 维速度/高度/接近率运动特征 A/B

## 问题
obs35 只有位置快照（self/opp u,v + 相对方位/距离），没有速度、垂直高度和距离变化率；难以区分追击/撤退/跳跃以及对手出招时的接近速度。
本实验在已有 83 维动作块后追加 16 维运动学特征 [83:99]。

## 实现
- runtime/action_history.py：ACTION_DIM_V4=83（保留旧 83），KIN_DIM=16，KIN_OFFSET=83，ACTION_DIM=99。
- `_kin_vec(row, prev_row, dt)` 用同回合上一拍与当前拍 pos（[x,y,z]；地面 y-z 投影，高度 h=(y-z)/√2）计算：
  - self/opp 地面速度 u/v、垂直速度、速度模长（4+4）
  - 相对速度 u/v (2)、接近速度 closing (1)
  - self/opp 归一化高度 (2)、双方朝向对方的接近分量 (2)
  - 距离变化率 (1)
- from_rows/from_row_full 在 [83:99] 追加；from_row_full(dim=56/74/83/99) 兼容旧档；ai_worker/ui_server 接受 action_feat_dim ∈ {0,30,56,74,83,99}。
- 一致性：live-20261215-120412 前 600 行 maxdiff99=0、maxdiff83=0、maxdiff74=0；16/16 列活跃。

## 数据与切分
- 临时数据集 `.tmp/ui_kin.npz`：71 文件 / 139273 行 / 10205 段 → 8878 样本 / 245 组 / 227 维（action_feat_dim=99, ninja_dim=36, extra_dim=57）。
- 固定 group 切分 seed=20261215：val 37 组 / 1188 样本，train 208 组；arm act83=202? 实际前 base+83=211 维，arm act99=全量 227 维。
- 8 seeds，PolicyNet(hidden128)、50 epochs、batch64、AdamW(1e-3,wd1e-4)+Cosine、类别权重 CE；脚本 `.tmp/_ab_kin.py`，日志 `.tmp/_ab_kin.log`，结果 `.tmp/_ab_kin.json`。

## 结果（8 seeds mean ± std）
| arm | dims | acc | bal_acc |
|---|---:|---:|---:|
| act83 | 211 | 0.47393 ± 0.00711 | 0.42430 ± 0.00765 |
| act99 | 227 | 0.51956 ± 0.00803 | 0.43597 ± 0.01216 |

- Δ(act99-act83) acc = +0.04563 ± 0.01113（2σ=0.02226，显著）；8/8 seeds 正向。
- Δ bal = +0.01167 ± 0.01748（2σ=0.03496，噪声内）；6/8 seeds 正向。
- 结论：总体准确率显著提升，平衡准确率未显著但未退化；作为增强观测上线，保留旧 83 档兼容。

## 生产更新
- 备份：`.tmp/backup_kin_2130/`。
- 重建 `data/ui_live35.npz`：8878 样本 / 245 组 / 227 维（ninja_dim=36, extra_dim=57, action_feat_dim=99）。
- 训练 `ckpt/ui_live35.pt`（seed0 50ep）：val_acc=0.4941, val_balacc=0.4501, majority=0.1553。
- 重启 ui_server（pid=30796）后 overview：model in_dim=227 action_feat_dim=99 compatible=True；旧备份 load_model=211/83；LiveTracker.observe 输出 (227,)；tests/run_all.py 4/4 PASS。
