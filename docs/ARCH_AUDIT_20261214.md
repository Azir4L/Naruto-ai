# 火影 AI 项目底层逻辑审查（2026-12-14）

范围：`runtime/` 采集链路、`train/` + `scripts/pipeline.py` 训练评测协议、观测契约、仓库卫生。只列有代码/数据证据的问题，每条给证据、影响、改法。

## P0 会影响结论可信度

### 1. 验证集被用来早停选模型（val 泄漏）
- 证据：`scripts/pipeline.py:145-152` 每 5 epoch 在 `va` 上算 balanced acc 并 `best = max(best, ...)`，最后报告的是 val 上的最优值（`pipeline.py:276`）。模型选择与报告用的是同一份 val。
- 影响：所有 VERDICT 的绝对值和「显著/噪声内」噪声底都被低估；训练越久越容易挑到 val 上的偶然高点。
- 改法：train 内部再切一份 es 集（按 file/group）做早停，val 只在最后评一次；或固定 epoch 不选点，直接报最后一轮。

### 2. 2σ 判据只覆盖 8 个 seed 的训练噪声，不含验证集抽样噪声
- 证据：`pipeline.py:256` `two_sigma = 2.0 * sd / sqrt(len(res))`；`pipeline.py:286` 用 `abs(d) > two_sigma` 判显著。`val_split.json` 有 40 个 val 文件；live A/B 的 val 只有 547 样本（`data/val_split_live.json` 3 个文件）。
- 数字：N=547、准确率≈0.16~0.5 时，验证集二项标准误 ≈ `sqrt(p(1-p)/N)` ≈ 0.012~0.021，是当前阈值 0.0016~0.0034 的 4~10 倍。
- 影响：「Δ=−0.0006 < 2σ ⇒ 噪声内」判噪声内是安全的，但「Δ>2σ ⇒ 显著」的结论不可靠，容易把验证集抽样波动当信号。
- 改法：配对比较（同一 val 样本逐样本对比两模型，bootstrap / McNemar），或阈值 = max(2*seed_sd/√n, 2*SE_paired)；并保留一份从不参与任何决策的 final test 批次。

### 3. 同一份冻结 val 被几百轮实验反复查看
- 证据：`pipeline.py:225-234` 默认复用 `data/val_split.json`；`reports/` 只留下 13 份 VERDICT，但历史实验远多于这个数（文档里几十节 A/B）。
- 影响：多次在同一个 val 上做「改/不改」决定，等同于对 val 过拟合；后面的「显著」越来越可能是 val 噪声。
- 改法：冻结 val 只做回归门槛；每次候选胜出后必须在新采集的、从未看过的批次上复验；记录已查看 val 的实验次数。

### 4. 动作标签时间对齐误差 + 长按派生动作无标签语义
- 证据：历史结论标签时间精度 ±133 ms（p99 约 260 ms），采集帧率约 10 Hz（一拍 100 ms）；`runtime/live_collect.py` 没有接入 KeyTracker（grep `KeyTracker` 在 live_collect 零命中）。
- 影响：单拍 ±1.3~2.6 拍的对齐误差直接抬高标签噪声；长按普攻/派生（如 aid=47）在采集端只是「按了一下」，模型学不到按下时长。
- 改法：采集端记录 keydown/keyup 的时间戳与按键码，离线按「按下时刻」对齐最近帧并单独打 long-press 标签；至少先加上下拍窗口一致性校验。

## P1 架构与维护

### 5. 观测维度版本碎片化、命名冲突
- 证据：`train/build_bc_atk.py:211-292` 有 obs34/35/40/42/44/50/52/76/82 及 `--use-obs-sub` 共 11 个开关，级联和互斥规则在 `:427-458`；`runtime/obs_contract.py:114` 的 `EXT_DIM_SUB=35` 与 `runtime/obs_sub.py:34,43` 的 `EXT_DIM_SUB=43` 同名不同义（前者是 35 维替身位，后者是 obs43 子技能块）。
- 影响：新增维度要同时改 build_bc_atk / live_to_npz / autoplay / collector 四处，靠注释和开关级联维持；导入 `OC.EXT_DIM_SUB` 会拿到 35 而不是 43，是现成的静默 bug 源。
- 改法：建立单一 `obs_spec.py`：每个维度有名字、版本、计算函数，`build_obs(row, version)` 唯一入口，版本号 + 位名哈希写进 npz/ckpt；删掉 flag 级联；`EXT_DIM_SUB` 改名消歧。

### 6. 训练侧与在线侧两套代码，无一致性测试
- 证据：离线维度在 `train/build_bc_atk.py` 和 `scripts/live_to_npz.py` 各自拼装（`live_to_npz.py:197-223`）；在线维度在 `runtime/autoplay.py`（329 KB 单文件，`:4135-4594` 拼 obs44/50/52/76/82）；`runtime/live_collect.py:782-803` 只额外产出 `v24/v43_tail` 审计字段。
- 影响：train/serve 特征偏移不会报错，只会表现为线上「不像人打的」。
- 改法：离线与在线共用同一个 build_obs；用一局历史录制做 golden 测试，断言两侧逐位算出的向量相同。

### 7. 无测试、无版本控制、探针与核心混放
- 证据：项目根无 `.git`；无 `tests/` 与 pytest 配置；`runtime/*.py` 1426 个，其中下划线开头的探针/一次性改动脚本 897 个（`_c13.py`、`_an*.py`、`_agent_patch.py` 等）与 `duel_ready.py`、`live_collect.py` 并列；`data/*.npz` 159 个共 1.52 GB（两个 `nn_state_*.npz` 各 699 MB）。
- 影响：无法回滚/对比改动（很多历史改动是「脚本改脚本」）；新代码误 import 探针、误跑考古脚本的风险高；磁盘与 grep/glob 成本持续上涨。
- 改法：`git init` + 一次基线提交；核心模块留 `runtime/`，探针迁 `probes/` 或 `.tmp/`；删除/归档重复 npz；给 obs 维度、split 不交叉、live_guard 预算各写一个最小测试。

### 8. 文档膨胀、与代码同步靠人肉
- 证据：`docs/` 80 个 md 共 1.97 MB（`BC_SCORE_FORENSICS.md` 511 KB、`STATE.md` 261 KB、`DEAD_ENDS.md` 166 KB），AGENTS.md 要求「不要通读」。
- 影响：每次交接都要 grep 定位，旧结论与新结论混在一起；靠「当轮写盘」纪律维持，容易漏。
- 改法：定期把已证否的结论压缩成短表，过程记录移 `docs/archive/`；STATE 只留当前基线/现状/待办。

## P2 运行时与稳定性

### 9. 采集可观测性差：整局没开录没有任何告警
- 证据：2026-12-14 20:39~20:45 整局日志只有 `[待机] tabs=0`，没有 `[★ 开录]`，用户事后才发现「刚打完一把没采到」；`live_collect.py` 无状态文件，`models/` 下只有预算账本。
- 改法：每拍/每 2 s 写 `models/live_status.json`（pid、how、cop 个数、tabs、是否开录、最后拍时间），对局结束（END_QUIET）时若未开录写一行醒目日志；一键脚本可查看。

### 10. 崩溃因果未闭环，预算账本不能预测崩溃
- 证据：20:13 对局内 2×40 MB 扫描 + 开录后 17 s 崩；20:45 纯待机 40 MB/轮（3 轮共 79→119 MB）也崩；但 20:09~20:11 同样 40 MB/轮 2 轮存活；历史「裸 dd 320 MB 不崩」与此矛盾。TP 在 12-14 10:04 更新后出现。账本里 `TICK_EST_MB=0.5` 与实测每帧 0.214 MB 不一致（`live_collect.py:54`）。
- 影响：目前所有「安全预算」都只是相关关系，无法给出可靠阈值；每次调参都在赌。
- 改法：做最小触发实验（每次只做一种操作：仅 `open /proc/pid/mem`、仅 `exec dd`、仅读 8 字节、仅持久 fd 读 24 KB @10 Hz，各 100 次/30 s），定位触发 libzyte 的根因；账本去掉与实际不符的估算项。

### 11. 全局可变状态跨模块共享
- 证据：`_COPBUF`（`duel_ready.py`）、`_PMS`（`live_read.py`）、单例 `_LR`、`_hold_fd` 等模块级状态；换局/换 pid 依赖多个 `_drop_caches` 调用点。
- 改法：收敛成 `LiveSession` 对象（pid + match_epoch + pms/cop + reader），外部只传对象不读全局；换局即新建对象。

## 建议执行顺序
1. 修 pipeline 早停泄漏 + 加配对 bootstrap（P0-1/2），重出最近 3 份关键 VERDICT。
2. 采集端补 keydown/keyup 时间戳（P0-4），再谈长按。
3. 合并 obs 契约 builder（P1-5/6），消掉 EXT_DIM_SUB 冲突。
4. git init + 探针归档 + 最小测试（P1-7）。
5. live_status.json + 崩溃最小触发实验（P2-9/10）。

## 执行状态（2026-12-14 22:2x）
- 已完成：P0-1（去 val 早停，固定 epoch，live35 0.1593）/ P0-2（配对 bootstrap + val 指纹，live43 Δ−0.0048 CI [−0.0194,+0.0102] 噪声内）/ P0-3（reports/val_usage.json 计数）/ P0-4 采集侧（runtime/live_input.py 侧车 keydown/keyup/长按 + scripts/live_input_report.py 离线对齐；采集器 pid 27492 已重启，待一局实机语料）。
- 下一步：P1-5/P1-6 观测契约与一致性测试，P1-7 git+探针归档+测试，P2-9 live_status.json，P2-10 崩溃最小实验，真血量零扫描来源。
- 详情：STATE.md §67。

## 执行状态（2026-12-14 22:3x 追加）
- P1-5 已完成：`obs_contract.EXT_DIM_SUB_READY=35` 替代旧 `EXT_DIM_SUB=35`，与 `obs_sub.EXT_DIM_SUB=43` 消歧。
- P1-6 已完成（24/35/43 档）：新增 `runtime/obs_spec.py` 为离线/在线唯一构建器；修复旧在线 v24 用当拍 CD 与离线上一拍不一致（实测 29/30 拍不等）和 v23 wall-clock/全局状态问题；`tests/test_obs_consistency.py` 通过。
- 采集器 pid 19060 已加载新代码；仍待一局实机语料验收按键侧车与 deep 审计向量。

## 执行状态（2026-12-14 22:4x 追加）
- P2-9 已完成：`runtime/live_collect.py` 每 2 s / 状态切换写 `models/live_status.json`（原子写），字段含 pid/how/cop/tabs/是否开录/最后拍时间/预算闸；未开录/空局打印醒目日志；新增 `scripts/live_status.py` + `scripts/看采集状态.cmd`。采集器已重启 pid 29800，实测状态文件正常刷新。详情 §69。


## 执行状态（2026-12-14 22:5x 追加）
- P1-7 已完成：naruto-ai/ 已 git init（未 commit）；.gitignore 屏蔽大数据/缓存/备份，当前 1152 个源文件入库预览；未引用探针 831 个（runtime 759 / 根 33 + .tmp_* 39）移入 archive/；新增 tests/test_obs_spec_contract.py、tests/test_pipeline_stat.py、tests/run_all.py 与 scripts/跑测试.cmd，3/3 通过。详情 STATE §70。
- 下一步：P2-10 崩溃最小触发实验（只读/非扫描优先，禁止触发闪退的扫描实验）与 TICK_EST_MB 账本对齐；P0-4 侧车流式落盘。


## 执行状态（2026-12-14 22:58 追加）
- P0-4 续已完成：runtime/live_input.py 侧车改为开录即写 + 1Hz 原子部分快照（partial=true），stop 写最终 _input_end；强杀最多丢 ~1s 事件。新增 tests/test_live_input_stream.py，tests/run_all.py 4/4 通过。
- P2-10 账本部分完成：删除 runtime/live_collect.py 的 TICK_EST_MB=0.5 死估算，统一为 DdReader._fetch 实测（每 frame 0.207 MB，单笔 0.164~0.316 MB，2 opens）；崩溃最小触发实验因当前实机记录中暂缓（已有 DEAD_ENDS AW5 对照）。
- 按键→aid 口径：44/231 是拿全部 act 做分母；157 个是走位/方向 act(0/2/4/6) 本不映射 aid，可映射 74 个中命中 44；scripts/live_input_report.py 已改为分口径显示。详情 STATE §71。
- 当前采集器 pid 6752 仍跑旧代码（session 223453 recording 中），未重启；新侧车流式需下次重启生效。
