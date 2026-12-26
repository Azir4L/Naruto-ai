# 动作历史观测块 A/B（2026-12-15）

## 结论
- 在现有 118 维（35 基础状态 + 32 真实忍者身份 + 51 秘卷/通灵/结构特征）上追加 30 维动作历史观测：**固定 group 验证集 8 seed 全部提升，显著。**
- 动作历史块只使用「上一拍我方动作、上一拍对手动作、当前拍对手动作」三类 one-hot（10 类×3=30 维），**不使用当前拍我方动作（即标签）**，避免泄漏。

## 口径
- 数据：data/ui_live35.npz（全量 7,661 样本 / 209 组；19:11 重建为 148 维，action_feat_dim=30）。
- 切分：固定 group seed 20261215，31 个验证组 / 1,185 样本，训练 6,476 样本。
- 训练：hidden 128，50 epochs，类别权重 CE，AdamW + Cosine，seed 0..7。
- 对照：118 维基线 vs 148 维（+30 动作历史），其余完全相同。

## 结果（8 seed 均值 ± 标准差）
| 指标 | 118 维基线 | +30 动作历史 | Δ |
|---|---:|---:|---:|
| val acc | 0.19916 ± 0.00751 | 0.31477 ± 0.01127 | **+0.11561** |
| val balanced acc | 0.24772 ± 0.00624 | 0.29568 ± 0.01245 | **+0.04796** |

- 逐 seed 全部提升：act acc 0.2979~0.3342，base acc 0.1890~0.2118。
- 按项目判据（|Δ|>2σ）：acc 与 balanced acc 均显著。

## 生产产物
- 数据集：data/ui_live35.npz，7,661 样本 / 209 组 / 148 维（action_feat_dim=30，ninja_dim=32，extra_dim=51）。
- 模型：ckpt/ui_live35.pt，meta in_dim=148, n_cls=17, action_feat_dim=30, obs_ver=obs35+ninja_id+items+actions。
- 该次随机切分 seed0 结果：val_acc=0.3340，val_balacc=0.2639，majority=0.1525。
- 备份（旧 118 维数据集/模型）：.tmp/backup_actions_1908/。
- 旧无动作历史模型仍可加载（load_model 返回 action_dim=0）；新模型在线 LiveTracker.observe 输出 148 维，尾部 30 维非零 3 个。

## 文件
- runtime/action_history.py
- scripts/live_to_npz.py（--use-actions）
- scripts/train_ui_model.py
- runtime/ai_worker.py
- runtime/ui_server.py
- runtime/ui_assets/app.js / index.html

## 复现
- A/B 脚本：.tmp/_ab_actions.py；日志 .tmp/_ab_actions.log；结果 .tmp/_ab_actions.json
- 固定切分：seed 20261215；验证组 31（1,185 样本）；train 6,476。