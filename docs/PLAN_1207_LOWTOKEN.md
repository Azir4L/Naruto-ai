# PLAN_1207_LOWTOKEN —— 省 token 训练计划（2026-12-07）

> **一句话结论**：CPU 不是瓶颈（建集 0.06 ms/行、训练 0.021 ms/行/epoch，本机实测），真正的杠杆是**建集留存率**——同一批采集只换开关就从 216 行涨到 3,392 行（×15.7）。下轮只做三件事：口径切 `--keep-move`、采 36 局（≈2.7 h、≈4,176 行）、人工只在 6 分钟里做奖励标定（人工通道目前产不出主线可训练行，缺一座 32→24 的桥）。
>
> 环境前提：torch 2.15.0+cpu / cuda False / numpy 2.4.6（lead 实测，**无 GPU**）→ 本文所有「省 token」= 省采集墙钟 + 省人工盯屏 + 省重复建集，与显存无关。

## 0. 三条硬结论（只看这三行也够）

| 编号 | 结论 | 证据 |
|---|---|---|
| C0.1 | **算力不是成本项**：1,000 行建集 0.06 s，40 epoch 训练 0.84 s；整轮（3 seed × 40 ep）≈16 s | 本机实跑：3,392 行建集 wall 0.4 s（含 0.3 s 冷启）；10,557 行 ×5 epoch python 侧 1.1 s（`train/train_bc_num.py`） |
| C0.2 | **留存率是 15.7 倍杠杆**：同一 3,392 行采集，默认口径只留 216 样本（6.4%），`--keep-move` 留 984（29.0%），`--keep-move --keep-still` 留 3,392（100%） | 本机实跑 `train/build_bc_atk.py` 三组对照；口径源码 `train/build_bc_atk.py` `--keep-move/--keep-still` |
| C0.3 | **人工代打现在 = 0 主线行**：human_rec 出的是 `frames + numeric32 + actions` npz，主线吃 jsonl 的 obs24/34；`runtime/obs_contract.py:153-184` 只有 `to_num32`（24→32），全仓无反向投影 | 本机 `np.load` 对比：主线 npz keys 为 `actions/dones/groups/next_states/rewards/states/usable`，人工 npz 为 `frames/actions/numeric/meta` |

## 1. 成本基线（全部本机实测，可复算）

| 项目 | 实测值 | 出处 / 命令 |
|---|---|---|
| 建集吞吐 | ≈0.06 ms/行（3,392+3,395 行 → 0.4 s，含 ≈0.3 s 冷启） | `py -u train/build_bc_atk.py --glob "*.jsonl" --only ... --use-obs34 --out .tmp/_b.npz` |
| 训练吞吐 | ≈0.021 ms/行/epoch（10,557 行 × 5 ep → python 侧 1.1 s） | `py -u train/train_bc_num.py --npz data/bc_all_g_obs34.npz --epochs 5 --seed 0` |
| 进程冷启 | ≈4.3 s（import torch） | 同上，整进程 5.4 s − python 侧 1.1 s |
| 采集节拍 | 10 Hz，一拍 0.1 s | `runtime/autoplay.py:4838` `--hz 10.0` |
| 采集墙钟 | ≈4.5 min/局 | `docs/PLAN_NEXT_EXPERIMENTS.md:153`（20 局 ≈1.5 h ≈2,400 拍）→ 据此折算；**未逐局计时，标【需核实】** |
| 每局行数 | ≈116 行/局 | 本机实读 `h51f_noatk`：2,323 行 / 20 局 |
| 截图路径上限 | 977 ms/帧 ⇒ ≈1 fps | lead 实测（`screencap -p`） |
| 坐标链 | 10 Hz 靠内存读，不受截图限速 | lead 实测：内存读 50.7 MB/s，256 KB/块 RPC |

**结论**：一小时采集 ≈ 13 局 ≈ 1,500 原始行；而一小时的训练足够跑 4,000 轮 epoch。**采集贵、训练便宜**，优化必须全部压在采集侧与留存率上。

## 2. 问题 A：四种组合的每千行成本 + 下轮采集量

**「有效行」定义**：进入 npz `states` 的一行（可直接训练的行），不是原始 jsonl 行。
**折算基准**：1 局 = 116 原始行 = 4.5 min（§1）。

| 方案 | 每千有效行需原始行 | 需要局数 | 墙钟 | CPU（建集 + 40 ep） | 增量信息 | 判定 |
|---|---|---|---|---|---|---|
| ① 脚本采集·默认口径（只留攻击帧） | 15,625 | 135 | 10.1 h | 0.06 s + 0.84 s | 有 | **最贵，弃** |
| ①' 脚本采集 + `--keep-move` | 3,448 | 30 | 2.25 h | 同上 | 有 | **采用** |
| ①'' 脚本采集 + `--keep-move --keep-still` | 1,000 | 9 | 40 min | 同上 | 有，但 71% 是 STILL（多数类基线 0.710） | 备选（需 `--cw inv` 配平） |
| ② 纯人工代打 | ∞（**0 主线行**） | — | 66.7 s 真人/千帧（15 fps） | 走旧视觉链 `train/train_bc.py`，无数字化成本 | **不进主线** | 现在不可用（缺 32→24 桥） |
| ③ 混采（人工按键 + 脚本记 obs） | 1,000 | — | ≈1.7 min 人工 + 1.7 min 采集 | 0.06 s + 0.84 s + 一次性建桥 | 最高 | 二期，先补桥 |
| ④ 纯离线复用历史批次 | 0 | 0 | 0 | ≈1.5 s | **≈0**（obs34 攻击帧 22,808 已训到 0.566 平台） | 只用于验证 |

**算式（可复核）**
- 15,625 = 1000 ÷ 6.4%；3,448 = 1000 ÷ 29.0%；135 局 = 15,625 ÷ 116；10.1 h = 135 × 4.5 min
- ② 的 66.7 s：`runtime/human_rec.py:657` `--video-fps 15` → 120 s 录 1,800 帧；1,000 帧 = 66.7 s 真人操作
- ④ 的边际≈0：`train/build_bc_fact.py:9-13` 原文「总行 380,163 / 有 obs34 157,535 / 攻击帧 22,808（obs34 10,557）只用这一份」；已训到 val_balacc 0.5661/0.5607/0.5590（`docs/TRAINING_PLAN_PLAIN.md` 验收①）

### 建议的下一轮采集量（可直接执行）

| 项 | 数值 | 依据 |
|---|---|---|
| 局数 | **36 局，分 3 批 × 12 局** | 3 批可做批间一致性（任一批不合格只丢 1/3） |
| 时长 | **≈2.7 h**（36 × 4.5 min） | §1 采集墙钟 |
| 预计原始行 | **≈4,176 行**（36 × 116） | §1 每局行数 |
| `--keep-move` 有效行 | **≈1,211 行**（现 984 的 1.23 倍） | 29.0% 留存 |
| 全帧口径备用 | 4,176 行 | 100% 留存 |
| 人工部分 | **2 局 × 3 min = 6 min** | 只做奖励标定与 HIT_EPS/HIT_RANGE 复核，不产训练行 |

**为什么不是 300 局**：现 obs34 池 15.7 万帧里只有 10,557 个攻击帧进训练集，1,200 行是 +11% 增量，先让 3 seed × 2σ（0.0158）判定有没有信号再加码。一次性采 300 局（22.5 h）在无 GPU、无自动化判据的情况下等于把成本押在未验证的假设上。

**为什么人工不是主力**：`human-1114` 那 3,395 行实测字段只有 `dep_opp/dep_self/dev/dist/duration/event/hopp/hp_o/hp_s/hself/hz/opp/pos_ok/self/src/type/wall/with_state`，`obs=0 / loc=0 / action=0`，坐标是毒锚点 `[-12345,-12345,-12345]`（首行 `"pos_ok":false`）→ 零动作标签，任何口径下都是 0 训练样本。人工通道**从未**产出过可训练数据。

## 3. 问题 B：省 token 的工程手段（命令级）

### B1 obs 维度裁剪：先别裁，先体检

- 5 个恒常量维 `CONST_DIMS=[4,13,14,22,23]`（`train/build_bc.py:89-97`：chakra_opp / item_summon / item_scroll / opp_protect / no_hit_time）删掉只省 5×128=640 参数（占 24,471 的 2.6%），CPU 差 <1% → **不构成省 token 的手段**。
- 但必须做「恒维体检」，防止假维度混入：
```powershell
py -c "import numpy as np;d=np.load('data/bc_1207m_obs34.npz');s=d['states'];print([(i,round(float(s[:,i].std()),6)) for i in range(s.shape[1])])"
```
判据：idx 4/13/14/22/23 的 std 必须为 0；idx 24..33（10 个 CD 就绪位）至少 6 个有方差。若 24..33 全 0 → `--real-cd` 没生效，这 10 维是死维，等于白扩。

### B2 obs24 vs obs34：用 3 seed 判定，不靠感觉

```powershell
# 同一份清单建两版（只差 --use-obs34）
py -u train/build_bc_atk.py --files .cap/_manifest_1207.txt --use-obs34 --keep-move --out data/bc_1207m_obs34.npz
py -u train/build_bc_atk.py --files .cap/_manifest_1207.txt            --keep-move --out data/bc_1207m_obs24.npz
# 各 3 seed × 40 epoch，读 val_balacc
0..2 | ForEach-Object { py -u train/train_bc_num.py --npz data/bc_1207m_obs34.npz --epochs 40 --seed $_ --out ckpt/_o34_s$_.pt }
0..2 | ForEach-Object { py -u train/train_bc_num.py --npz data/bc_1207m_obs24.npz --epochs 40 --seed $_ --out ckpt/_o24_s$_.pt }
```
判据：两版均值差 **> 2σ = 0.0158** 才留 obs34（σ 口径见 `docs/TRAINING_PLAN_PLAIN.md` 验收②「时间留出 +0.0880，2σ 0.0158」）。
先验方向支持 34：`runtime/obs_contract.py:82-101` 记录加 CD 就绪位后规则分类器留出 acc 0.254 → 0.504（H(a|dist) 2.835 bit → H(a|dist,CD) 1.662 bit，MI 0.346 → 1.518）。
obs42/50 只在 `ab_noise` 出 2σ 信号时启用：`py -u train/ab_noise.py --npz <npz> --seeds "0,1,2,3,4" --epochs 120 --val-split .20`。

### B3 一次建集、多次训练（固定顺序，别反）

```powershell
# 1) 建集一次（0.1 s）
py -u train/build_bc_atk.py --files .cap/_manifest_1207.txt --use-obs34 --keep-move --out data/bc_1207m_obs34.npz
# 2) 校验侧车一次（形状/组数/in_dim）
py -c "import sys;sys.path.insert(0,'runtime');from ds_meta import check_npz;print(check_npz('data/bc_1207m_obs34.npz',{'in_dim':34}))"
# 3) 只改 seed / 超参重复训练（每次 ≈5.4 s，其中 4.3 s 是冷启）
0..4 | ForEach-Object { py -u train/train_bc_num.py --npz data/bc_1207m_obs34.npz --epochs 40 --seed $_ --out ckpt/_s$_.pt }
# 4) 评估一次（读 npz + ckpt，不重训）
py -u train/eval_bc.py --npz data/bc_1207m_obs34.npz --ckpt ckpt/_s0.pt --split-key group --by-file
```
成本：建集 0.1 s + 5 次训练 27 s + 评估 5 s ≈ **32 s 一轮完整对照**。「跑一晚上」在本项目不成立。

### B4 改一行≠重跑全链（改什么跑什么）

| 你改的是 | 要重跑 | **不要**重跑 | 依据 |
|---|---|---|---|
| 奖励常量 `runtime/nrt_env.py:78-117` | 只重新采集（新批） | 旧集、旧 ckpt 全部保留 | 奖励不进 obs；npz 的 `rewards` 只喂 PPO |
| 建集口径（`--keep-move/--use-obs*`） | 只跑 `build_bc_atk` | 不重采 | 一次采集可建多版 |
| 模型超参（`--hidden/--lr/--epochs/--cw`） | 只跑 `train_bc_num` | 不重建集 | npz 已含 states/actions |
| 评估口径（`--holdout/--split-key/--bins`） | 只跑 `eval_bc` | 不重训 | eval 只读 npz + ckpt |
| 键位表 / 人工通道 | 只重跑人工采集 | 不碰 teach 批 | 两条链产物不同（C0.3） |

**踩过的坑（写进纪律）**：`build_bc_atk` 默认 `--glob="*1105-*.jsonl"`，且 `--only` 在 glob **之后**过滤 → 只传 `--only` 会得到「23 → 0 个文件」。本轮一律用 `--files` 显式清单（`train/build_bc_atk.py:163-172` 已注明 v18nf 因 glob 不可复现而改用清单）。

### B5 meta.json 按 hash 跳过未变批次：现状没有 hash，用外部清单补

- 事实：`runtime/ds_meta.py:76-122` `write_npz_meta` 固定字段只有 `file/states_shape/actions_shape/actions_len/classes/n_classes/n_groups/flags/git/timestamp/keys`，**不含任何输入文件内容哈希或 mtime**；`check_npz`（:130-172）只校验形状与 in_dim，抓不住「源文件换了但 npz 没重建」。
- 零改 .py 的补法（PowerShell 生成 sha256 清单，与 npz 侧车并列）：

```powershell
Get-ChildItem .cap\*.jsonl | Where-Object { $_.Name -match '1119-|1207-' } |
  ForEach-Object { "{0}`t{1}`t{2}" -f $_.Length, (Get-FileHash $_.FullName -Algorithm SHA256).Hash, $_.Name } |
  Set-Content .cap\_manifest_1207.sha256.txt -Encoding UTF8
```
判据：清单 hash 与上次一致 **且** `check_npz` 通过 → 跳过 build（省 0.4 s，真正价值是防「忘了重建 npz 就开训」）。
配套：把 `--files` 清单存成 `.cap/_manifest_1207.txt`（每行一个绝对路径），建集与校验都读它。

## 4. 问题 C：人工采集实操协议

**结论**：人工通道只在满足 4 个先决条件后才能算「可用」；在此之前它只能做**奖励标定**（不许它进训练集）。

### C0 先决条件（缺一条，人工数据一律不进训练）
1. `--keys` 必须开（默认 True：`runtime/human_rec.py:663`；`--no-keys` 才关，:665）；键位表必须解析出 ≥8 个键（判据见 C3-①）。
2. 启动后必须出现「键采样 … 按键 down/up 事件 … → 动作 N 个」且 **N > 0**（`runtime/human_rec.py:755`）。旧版 main 只起 MouseTracker → 「打两分钟鼠标只按 1 次」的根因。
3. 动作分布里必须出现 ≥3 类技能键（9..16），全部是移动键 = 键位表没映射上（:775）。
4. 主线要能吃：需要 `32→24` 投影 + 位置语义统一（`runtime/obs_contract.py:37-41` 明写 24 维 `self_y/opp_y` 是场地包围盒归一化纵深、32 维是屏幕像素 y，facing 在 32 维是布尔）。**这座桥不存在**（全仓 grep 无 `from_num32`），属待写代码，本轮不做。

### C1 用户要做什么（6 分钟脚本）
- 开一局训练场（木桩/无敌人攻击），等「键采样」那行日志出现再动。
- **先别猜键**：跑一次 `--dry-run`，日志会打出 `键名→动作名` 的映射（`runtime/human_rec.py:705-709`，形如 `  J→ATTACK  K→SKILL1 …`）。**这张表才是你要按的物理键**——它来自你自己在雷电里配的 `.kmp`（解析规则 :368-375，优先级 `--keymap` > `models/pain_keymap.json` > 自动扫 `D:\leidian\LDPlayer14\vms\customizeConfigs\com.tencent.KiHan*.kmp`，:363-365）。表是空的就等于键盘全废（:711）。
- **键盘（按 dry-run 打出的映射）**：普攻 15 下（每下间隔 0.5 s，点打不要长按——按住只算一次，`keys_to_actions` 用 held 集去 autorepeat，:313-342）；技能 1/2/3 各 5 次，间隔 ≥1 s；替身 3 次（**尽量在被攻击时按**，木桩场可按空替做对照）。
- **鼠标（走位与摇杆）**：摇杆左右各走 10 步（WASD 摇杆四向会被投到 8 向里的 N/E/S/W，见 :358 注释）；轻点左键 20 次，每次落在角色身上，不要点空地（点空地计入 `misses`，拉低 `hit_rate`）。
- 时长 3 min/局，打 2 局（共 6 min），两局之间**不要**重启游戏（换局会重置 last_hit_t，不影响采集）。
- 打完立刻 Ctrl+C，确认日志末尾出现「动作分布」与「未命中… %d 次」。

### C2 agent 要做什么（命令 + 看哪些字段）
```powershell
# 干跑 20 s，只看识别不存盘（最快验键位表）
py runtime/human_rec.py --seconds 20 --dry-run
# 正式采集
py runtime/human_rec.py --seconds 180 --out train/data/demos/human_1207.npz
# 落盘后审判据（不改 py，直接读 npz meta）
py -c "import numpy as np;d=np.load('train/data/demos/human_1207.npz',allow_pickle=True);m=d['meta'].item();a=d['actions'];import collections;print('n',len(a));print('dist',dict(collections.Counter(a.tolist())));print('keys',m.get('keys'));print('hit_rate',m.get('hit_rate'))"
```
盯的日志字段（原样）：`键位表：来源=%s，解析到 %d 个键`（:697）+ 紧随的 `键名→动作名` 映射行（:705-709，空表时是 :711 的 `!! 键位表为空`）、`键采样 %d 次，其中窗口内 %d 次；按键 down/up 事件 %d 条 → 动作 %d 个`（:755）、`识别到 %d 个动作（鼠标 %d + 键盘 %d，合并去重后）`（:760）、`动作分布: %s`（:775）、`未命中（点在空白处）%d 次`（:778）。

### C3 这一批可用的 4 条机器判据（全部可在 npz / 日志上判）
| # | 判据 | 阈值 | 判定方式 |
|---|---|---|---|
| ① | 键位表解析键数 | **≥ 8** | 日志「解析到 %d 个键」（:697）；0 或触发 :711 的「键位表为空」→ 直接作废 |
| ② | 键盘动作数 | **> 0 且 ≥ 鼠标动作的 30%** | 日志「键盘 %d」/「鼠标 %d」（:760）；只采鼠标就是旧 bug 回归 |
| ③ | 动作覆盖 | 出现 **≥3 类** 9..16 中的键 + ≥2 类移动键 | `meta.actions` 直方图（:775） |
| ④ | 有效点击率 | **≥ 0.80** | `meta.hit_rate = 1 − misses/len(seq)`（:796）；<0.8 说明点空白太多，重打 |

附加（新写代码才有）：坐标有效率 `pos_ok` ≥95%、且 `dist` 唯一值 ≥3（`metadata` 目前不含这两项，需另存日志）。

## 5. 问题 D：奖励方案对齐
→ 全部内容在 **`docs/REWARD_ALIGN_1207.md`**。三行摘要：
1. 11 个 R_* 里只有 4 个在真正塑形（伤害 30 / 受击 -25 / 胜 ±20），4 个在本轮语料里触发 ≤4 次，1 个（`R_CHAKRA_WASTE`）触发 **0 次**，还有 1 条 `R_SUB_WASTE * 0.0` 死分支（`runtime/nrt_env.py:702`）。
2. `R_IDLE_LONG` 与 `R_IDLE_CAP` 绝对值相等（0.2）→ 「斜坡」实际是阶梯：不交战 4 s 后 -0.2/步恒定，`min(3.0,·)` 的 ×3 分支永远被截平。
3. 对齐只需用户 2 分钟回答 6 个二/三选一，答案落 `docs/REWARD_ALIGN_LOG.md`。

## 6. 问题 E：三种必须停下来问用户的情况

| # | 停手信号（机器判据，出现即停） | 为什么要停 | 问什么（一次问完） |
|---|---|---|---|
| S1 | 新批 `dist_ok < 95%` 或 `pos_ok < 95%`，或 `pos_why` 里 `pos_wait` 占比 >30% | 坐标链坏 = 数据不可救（1119c 的 `pos_ok 96.9%` 但 `dist_ok 27.5%` 就是先例，`docs/PROPOSAL_1119E.md` §0） | 「坐标链要不要先修（补第二级降级 + 让 pos_ok 说真话）再采？还是接受只采近距离批？」 |
| S2 | 3 seed 训练后 val_balacc 相对基线提升 < 2σ（0.0158）**且** 新增行数已 ≥ 现池的 20% | 继续采只是线性烧时间，先换维度/口径 | 「是加采集量（约 +2.7 h/轮），还是先花时间写 32→24 桥换数据源？」 |
| S3 | 需要改动 `runtime/nrt_env.py:78-117` 任何一个常量，或用户对某局回放的「该不该出招」判断与现常量矛盾 | 奖励语义是用户的判断，agent 无权代填；改错会污染整批采集的判据 | 「`REWARD_ALIGN_1207.md` 的 Q1~Q6 请勾一遍（2 分钟），选完我按勾选改并记日志。」 |

补充（不属三停，但要登记）：① 有人提出用 GPU/换机器 → 与「省 token」目标正交，先确认预算；② 出现 `hp None` 崩溃（`runtime/autoplay.py:4357` `dd=max(0.0, prev_o-o2)` 未判 None，`docs/ACCEPTANCE_1119E.md` §五 ①）→ 属 P0 bug，先修再采。

## 7. 下一轮执行清单（复制即跑）

```powershell
# 批次 0：清单 + 校验（0 成本）
Get-ChildItem .cap\*.jsonl | Where-Object { $_.Name -match '1207-' } | ForEach-Object { $_.FullName } |
  Set-Content .cap\_manifest_1207.txt -Encoding UTF8

# 批次 1（12 局，≈54 min）—— 参数逐项来自唯二 dist_ok=100% 的批（h51g/h51h）
py -u runtime/autoplay.py --run --hz 10 --tag teach-1207-a1 --episodes 12 --real-cd --skill-gate --atk-cd 0.40
# 采完立刻判（不判不采下一批）
py -u scripts/_batch_verdict.py --dir .cap\teach-1207-a1   # 【需核实：脚本不存在，用 §C/§6 的字段手判或临时 py -c】

# 建集（一次）
py -u train/build_bc_atk.py --files .cap\_manifest_1207.txt --use-obs34 --keep-move --out data/bc_1207m_obs34.npz
py -c "import sys;sys.path.insert(0,'runtime');from ds_meta import check_npz;print(check_npz('data/bc_1207m_obs34.npz',{'in_dim':34}))"

# 训练 3 seed + 评估
0..2 | ForEach-Object { py -u train/train_bc_num.py --npz data/bc_1207m_obs34.npz --epochs 40 --seed $_ --out ckpt/_1207_s$_.pt }
py -u train/eval_bc.py --npz data/bc_1207m_obs34.npz --ckpt ckpt/_1207_s0.pt --split-key group --by-file
```

**每批后的三判据**（任一不过就停，见 §6-S1）：`dist_ok ≥ 95%` / `pos_ok ≥ 95%` / 该批 `hit` 数 > 0（本机实读口径：`h51f_noatk` 2,323 行 119 hit 9.564 dmg，`smoke_1119b` 108 行 0 hit 是负例）。

## 8. 待核实（缺什么证据）

| 项 | 缺什么 | 影响 |
|---|---|---|
| 4.5 min/局 | 没有逐局计时日志，只有 `docs/PLAN_NEXT_EXPERIMENTS.md:153` 的估算 | 36 局的「2.7 h」是估算值，误差可能 ±30% |
| +1,200 行能否被 2σ 检出 | 历史上没有「+23% 数据量」的对照实验 | 决定 §2 采集量是不是最小可行值 |
| 32→24 投影的工作量 | 未做过；位置语义（`runtime/obs_contract.py:37-41`）差异需要逐帧对照验证 | 决定选项③混采什么时候可用 |
| `scripts/_batch_verdict.py` | **不存在**，§7 里是我给的名字 | 要么手判，要么另写（属 .py，本轮不做） |
| `human_rec` meta 是否含 pos_ok/dist | 当前 meta 只有 `source/window/clicks/hit_rate/keys`（`runtime/human_rec.py:796-799`） | 判据 C3 只能靠日志，不能靠 npz |

---
*本文只写计划，未改任何 .py，未做 git 操作。所有数字标注了 `文件:行号` 或本机实跑；无法核实的标【需核实】。*
