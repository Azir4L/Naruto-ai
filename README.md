# 火影 AI（Naruto-ai）

火影忍者手游自动战斗 AI 的本地工程项目：只读内存采集游戏状态 → 状态/动作历史特征 → 行为克隆（BC）训练 → 实时控制台与实机控制。

> 仓库面向公开协作前已做本地路径/云端主机/账号标识脱敏；真实采集、模型权重与本机内存表不入库。

## 目录结构

| 目录 | 内容 |
|---|---|
| `runtime/` | 运行时：采集器、AI worker、动作历史/观测特征、控制台（`ui_server.py`，默认 `http://127.0.0.1:8772`） |
| `train/` | 训练代码（PyTorch，CPU 可跑） |
| `scripts/` | 建集/训练/评测/合并入口（`train_ui_model.py`、`live_to_npz.py`、`dagger_merge.py` 等） |
| `device/` | 设备侧读取器 C 源码（NDK 编译） |
| `tests/` | 回归测试（`py tests/run_all.py`） |
| `docs/` | **必读**：`STATE.md`（当前基线/现状）、`DEAD_ENDS.md`（已证否路线）；其余为各阶段分析与流程记录 |
| `reports/` | 各轮受控实验报告与判决（`VERIFY_*.md`、`VERDICT_*.md`） |

## 运行环境

- Windows 10/11 + Python 3.11（本机 3.11.9）
- PyTorch CPU（本机 `2.15.0+cpu`，无 GPU，建集约 12–15 s、8 seed 训练约 45–60 s）
- 雷电模拟器 14（LDPlayer）+ root adb；adb 路径见各脚本默认值或环境变量
- 安装依赖：`pip install -r requirements.txt`

## 快速开始

```powershell
# 回归测试
py tests/run_all.py

# 启动控制台（浏览器打开 http://127.0.0.1:8772）
py -u runtime/ui_server.py --port 8772 --open 1

# 从 live 采集重训（控制台「训练」页或命令行）
py -u scripts/train_ui_model.py --epochs 45
```

## 数据与模型（不入库）

`.cap/`（原始采集）、`data/`（npz 数据集）、`models/`（内存表/地址缓存）、`ckpt/`（模型权重）、`.tmp/`（实验临时产物）、`dist/` 等体积大且含本机/游戏数据，已在 `.gitignore` 中排除。需要分享模型请走 GitHub Release 附件，勿提交进 git 历史。

## 当前基线（2026-12-26）

- 数据集：`data/ui_live35.npz`，26,807 样本 / 771 组 / 192 sessions，特征 262 维（obs35 + action_history 99 + ninja 60 + items 48）
- 任务：17 类动作分类；生产 ckpt `ckpt/ui_live35.pt`（12-25 19:02，50 epochs，seed 0）：val_acc 0.5011 / val_balacc 0.4701（自身随机切分）
- 固定切分 8-seed 对照（`reports/VERIFY_newdata_20261226.md`）：截至 12-19 acc 0.50942±0.00559；全量含 12-21/24/25 acc 0.51556±0.00289（Δ +0.00614，2σ 0.01174，噪声内，7/8 seeds 正向）；仅新素材 0.43745±0.00790（显著变差）
- 训练轮数（5-seed、Cosine T_max=K）：val_acc 在 K=45 达峰（0.51846）；K>60 过拟合（K150 0.48128，train_acc≈1.0）、K≤20 欠拟合。建议 45（设置里 50 可接受）
- 详细结论与踩坑：`docs/STATE.md §110`、`docs/DEAD_ENDS.md CJ 节`

## 说明

- 根下 `HANDOFF_*.md`、`PROGRESS_1114.md`、`README_DELIVER_LOCAL.md` 为早期（11 月）阶段记录，内容已过时，以 `docs/STATE.md` 为准。
- 采集数据、模型权重与内存表均需本机重新生成或从 Release 获取。
