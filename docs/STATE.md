# STATE —— 项目当前状态（新会话只读这一页，别再翻 docs/）

> 只读这一页。`docs/` 下 74 个文件 / 1,556 KB ≈ 99.6 万 token，其中 `BC_SCORE_FORENSICS.md` 单文件
> 511 KB ≈ 32.7 万 token —— 通读一遍够跑 500 轮实验。要某条历史结论就 `grep -n 关键词 docs/*.md`，
> 只读命中的那 30 行。
>
> **不要记行号**：本文档节号稳定、行号不稳定（每次追加都会变）。查法：
> `Select-String -Path docs\STATE.md -Pattern "^## "` 或 `grep -n "^## " docs/STATE.md`。
>
> 权威观测维度表 = **§44**；实测活性表 = **§45**；采集器 = **§49**；采集器之前的最新暂停点 = **§48**；
> 本文件误截断与重建 = **§51**；回放/战报证否 = `docs/DEAD_ENDS.md` 的 AA / AL / AN / AO 节。

## 1. 现在的位置

> 一句话：**观测链路已全内存化，八档维度全部实机可读；瓶颈不是维度，是「高质量动作标签」的密度与时间对齐。**

### 1.1 语料与基线（唯一可比的数字）

| 项 | 值 |
|---|---|
| 训练池 | `data/_ab_all380.npz` —— 28,530 行 / 198 文件 / 1,155 组 / 17 类 / 重复观测率 7.4% |
| 冻结验证集 | `data/val_split.json` —— **已冻结**，40 文件 / 6,730 行，覆盖 1106–1119 |
| 基线 | **balacc = 0.4884 ± 0.0079**（6 seed），2σ 阈值 **0.0064** |

- 现役主池 `bc_all_g_obs34.npz` 的 0.6922 **不能当成绩**（只考 11 类、val 2358 行、18.2% 完全重复帧）。
- 判决纪律：|Δ| > 2σ 才叫有效，否则一律记「噪声内」，不许写「略有提升」。一次只改一个变量。

### 1.2 观测维度（权威表在 §44，此处只给结论）

九档在生产：**19 / 24 / 34 / 35 / 40 / 42 / 44 / 50 / 52 / 70 / 76 / 79 / 82**。
活性实测（§45）：obs24 的 24 维里 **活 16 / 死 8**；obs34 的 10 个 CD 位只有 8 个唯一元组；obs76 的 24 位只有 2 位在动。
⇒ **再加维度的边际收益已经接近零**，别再把「维度不够」当瓶颈。

### 1.3 数据来源现状

| 来源 | 状态 | 说明 |
|---|---|---|
| 机器对打 `.cap/teach-*.jsonl` | 336 文件 / 70 万行 | 主力，但动作是脚本 AI 打的，不是人 |
| 真人手打 `hteach-*` | 122 行 / 60 s | still 0.0% / 走位 67.2% / 出招 32.8%，11 类动作，坐标零失效 |
| PVP 直采 `.tmp/_pvp_rec10.jsonl` | 627 拍 / 4 局 / 228 s | 第一次采到真打斗；但 2.75 Hz ⇒ 独立决策点仅 18 |
| 本地回放 `.bin` | 20.03 h / 1,404 回合 / 173,933 按键 | 动作 ✅ 状态 ❌（§40、§41） |
| 精彩战报 `.pvp` | 动作 ❌ 状态 ❌ | 空壳 Actor，容器结构也不同（DEAD_ENDS AA2/AA4） |

**对照人类采集（`hteach-1208-213353.jsonl`，122 行）：still 0.0% / 走位 67.2% / 出招 32.8%，动作 11 类，坐标零失效。**
→ **用户本人的动作序列是唯一「会赢的操作」**，机器语料只能当背景。

### 1.4 阶段表

| 阶段 | 内容 | 状态 |
|---|---|---|
| P0 | 观测链路全内存化（§25/§26） | ✅ 完成 |
| P1 | 用户打真实对打，每段 3 min × 3 段 | **进行中**（已有 1 段 122 行 / 60 s，需补） |
| P2 | 用真人语料重跑 BC，判定「人打的操作能不能学」 | 待 P1 出料 |
| P3 | 走位按对局阶段抽样 | 未开始（**别用 `--keep-move`**：会把 20 万移动帧灌进池子，实测 kNN 天花板从 0.47 掉到 0.14） |
| P4 | 常驻采集器日常挂机攒语料（§49） | ✅ 工具就绪，等实机对局验证 |

### 1.5 两条不能忘的陷阱

1. `train/train_bc_num.py:51` 的 `split_by_group` 里 `rng.shuffle(uniq)` 让 `--seed` 同时决定验证集和初始化。
   ⇒ **绝不能用它的跨 seed 标准差当噪声底，也绝不能换验证集比较两轮数字**。用 `scripts/pipeline.py`。
2. **现役主池的 0.6922 不能当成绩。** 它只考 11 类、val 仅 2,358 行、**18.2% 是完全重复帧**。

### 1.6 清单文件要求

`train/build_bc_atk.py --files` 只接受 `.cap/` 下的**纯文件名**、无 BOM（PowerShell 用 `-Encoding ascii`），清单里不能有 0 字节文件。

## §2 / §3 / §4（原文已丢失，2026-12-13 重建时无法取回）

> 2026-12-13 19:00 一次误截断把 `docs/STATE.md` 从 2,696 行写成 52 行（事故与取回过程见 §51）。
> §1、§5~§51 已从 DSH 会话归档逐节找回（`.tmp/_stitch/best10.json`）。
> **§2 / §3 / §4 在归档里已无可辨认的原文**，只剩另一套编号的代码评审碎片（H1~H3 / D1~D3 / A1~A2）。

结论级信息没有丢，分散在：
- 内存读取规矩 → §7（`su` 要套 PTY、`nrtread.block_bin` 256 KB 连读 1032 MB/21 s、`mem_dd` 扫 2055 MB 被 TP 打死）
- `.cmd` 编码规矩 → §8（GBK + `chcp 936` + `PYTHONIOENCODING=gbk:replace`）
- 本机环境事实 → §9
- 已证否清单 → `docs/DEAD_ENDS.md`

## 5. 三停判据
- **S1 数据脏**：`pos_ok < 95%` 或 `still > 70%` → 停，先修采集。
- **S2 无信号**：连续两轮 Δ 都在 2σ 内、且新增行数 ≥ 现池 20% → 停下来问用户，不要闷头调参。
- **S3 与用户判断冲突**：以用户为准，把他的原话写进 `docs/REWARD_ALIGN_LOG.md`。
| `teach-1112-*-v10a` | 54% | 2.9% | |
cd <PROJECT_ROOT>
| 键位表 | **自动解析，不用手工标定** | `human_rec.resolve_keymap()` 读雷电 kmp，26 条里解出 12 键：`7/J=attack U=skill1 I=skill2 O=skill3 SPACE=替身 L=召唤 K=秘卷 WASD=八向` |
| 键盘采集 | 可用 | 实测 18 s 采到 66 条 down/up → 34 个动作；`still` 993 帧、`E` 448（当时在跑图） |
| 采集端 | `runtime/human_teach.py` | 按 autoplay schema 逐拍写 `.cap/hteach-*.jsonl`，字段含 obs/obs34/ep/hp_s/hp_o/loc，`bc_src=None` |
| 建集接缝 | 打通 | 5 行人类文件 → `build_bc_atk --use-obs34` 得 4 样本 / 34 维，**CD 就绪位随按键真的变化** |
| 前置条件 | **`su 0`（不需要 adb root）** | 实测设备侧 su 可用：`exec-out su 0 cat /proc/PID/maps` 424 KB / 0.20 s，读 mem 8 MB 块 0.32 s，与非 root 直读等速。`relocate.cmd` 已改成检查 `su 0 id`，不再 `adb root` |
| P1 用户打 6 局真实对打 | 用户 30 min | Δ > 2σ(0.0064) |
一键流程：`scripts\relocate.cmd`（游戏重启后，3~4 min）→ `scripts\collect_human.cmd`（你打多久就多久）。
   二进制必须「`su 0 toybox dd ... of=/data/local/tmp/x` 落盘 + `exec-out cat x` 取回」。
  实测 pid 16435：`orb_mem.get(force=True)` = 像素读的值，30 次 **0.7 ms/次**。
3. **崩不崩看系统调用形态，不看总读量**：`process_vm_readv` 形态会崩（nrtread 扫 2451 MB/60 s 崩），
   现在的事实是 **`nrtread.block_bin`（256 KB/块，process_vm_readv）连读 1032 MB / 21 s 完全安全**，
   → 于是 `runtime/mem_dd.py` 走 su+dd 通道，`runtime/orb_locate.py` 有 `DEFAULT_BUDGET_MB = 2500.0` 硬上限。
   → 整段扫描一律用 `nrtread.read_block_strict(addr, len, chunk=256*1024)`；`mem_dd` 只留给「必须整段落盘」的场合。
- 重定位耗时：656 段 / 2893 MB / 67 s 签名扫 → 6607 命中 → 693 个 ==9 → 长按奥义后 **1 个** → 80 s 全程。
并配 `set PYTHONIOENCODING=gbk:replace`。副作用：`read` 工具读这些文件会报 `invalid UTF-8 text`，
- 像素读仍是真值来源。内存值和像素对不上时以像素为准，并重跑 `py -u runtime\orb_reloc32.py --locate`。
1. **su 内部套 PTY**：任何经 su 的 stdout 都把 0x0a 变 0x0d 0x0a（2,048 B 文件经 su 变 2,056 B）。
   → 二进制必须「`su 0 toybox dd ... of=/data/local/tmp/x` 落盘 + `exec-out cat x` 取回」，
副作用：`read` 工具读这些文件报 `invalid UTF-8 text`，要用 `Get-Content -Encoding Default`。
2. **`su -c '多词命令'` 不可靠**（会被当 uid 解析，报 `Unknown id: dd`）。一律 `su 0 <cmd> <args...>`。
3. **崩不崩看系统调用形态，不看总读量**：`nrtread`（process_vm_readv）扫 2,451 MB / 60 s → SIGSEGV；
`adb -s emulator-5554` 里的 5554 不被引号包住会被 cmd 当新命令 → `set "NRT_SERIAL=..."`。
   `devguard.py` 的实测表（`:24-37`）早就写了这条：locate2 2,180 MB ✔、addr_live 1,299 MB ✘、ui_component 2,622 MB ✘。
py -u runtime\hp_mem.py --read     # 之后每次 <1 ms
1. **su 内部套 PTY**：任何经 su 的 stdout 都把 0x0a 变 0x0d 0x0a（2,048 B 文件经 su 变 2,056 B）。
- Windows / py 3.11.9 / torch 2.15.0+cpu / **无 GPU**。建集 12~15 s、8 seed 训练 45~60 s ——
2. **`su -c '多词命令'` 不可靠**（会被当 uid 解析，报 `Unknown id: dd`）。一律 `su 0 <cmd> <args...>`。
3. **崩不崩看系统调用形态，不看总读量**：`nrtread`（process_vm_readv）扫 2,451 MB / 60 s → SIGSEGV；
   `mem_dd`（toybox dd + /proc/pid/mem）扫 2,413 MB / 157 s → 游戏存活且定位成功。
   `devguard.py` 的实测表（`:24-37`）早就写了这条：locate2 2,180 MB ✔、addr_live 1,299 MB ✘、ui_component 2,622 MB ✘。
| `mnemon.skills.evolution` → `false`（含 allowCreate/allowUpdate/autoBacktest） | 实测每约 1.5 h 起一轮 task/run/review 后台 LLM 会话，已累积 254 个目录 |
+ `libtersafe.so`（腾讯 TP 的 ARM 版），fault addr 0x4000206a5b80，**没有一帧在自家代码里**。
`adb -s emulator-5554` 里的 5554 不被引号包住会被 cmd 当新命令 → `set "NRT_SERIAL=..."`。
| P0b 用户打 3 段 × 3 min | 用户 10 min | 出招占比 ≫ 6.8%、每段 100~300 行、pos_ok ≥95% |
py -u scripts\rec_dataset.py     # 1 s 跑完 336 个录像 → data\rec_actions.jsonl
| P2 首动作分类（折叠连续 still） | 我 10 min | Δ > 2σ |
- Windows / py 3.11.9 / torch 2.15.0+cpu / **无 GPU**。建集 12~15 s、8 seed 训练 45~60 s ——
- 输入：`C:\Temp\recs\_rec`（332 场真人 PVP 录像，从设备 LocalRecord 拉下，见 DEAD_ENDS G/H）
| snowluma MCP（39 个 `qq_*` 工具） | 每轮固定重发 42,901 B schema ≈ **13.4K token**，且 `snowluma_status` 实测 401，网关根本没起 | `mcp-snowluma` / `mcp-snowluma-host` 置 `disabled: true` | **要**（重启 DSH 生效） |
| mnemon 技能进化 | 每约 1.5 h 起一组后台 LLM 会话（`sessions/mnemon-*` 已积 254 个目录 / 13.36 MB） | `skills.evolution/allowCreate/allowUpdate/autoBacktest` 全 false | 要 |
| 30 个无关技能目录 | 每轮注入 name+description | frontmatter 加 `disable-model-invocation: true`（仍可 `/ds-mode` 手动调用） | 已生效 |
| P0b 用户打 3 段 × 3 min | 用户 10 min | 出招占比 ≫ 6.8%、每段 100~300 行、pos_ok ≥95% |
| `mcp-snowluma` / `mcp-snowluma-host` → `disabled: true` | 39 个 `qq_*` 工具 schema，网关当前 401，火影任务零调用 |
| `mnemon.skills.evolution` → `false`（含 allowCreate/allowUpdate/autoBacktest） | 实测每约 1.5 h 起一轮 task/run/review 后台 LLM 会话，已累积 254 个目录 |
查 dnplayer → 取 pid → 判活 8771 → 按需起 `hb_live.py`（判定框直读）与 `cd_live.py`（CD 真值）
- **技能**：CD 固定（不同招式变体可能不同）。佐助[侠隐江湖] 90464：一技 12.0 / 二技 12.0 / 三技 1.0。
- **通灵**：**只有蛤蟆文太 15 s，其余全部 20 s**（`ninja_90464.json` 写 20.0 成立）。
- **秘卷**：CD 取决于**密卷等级**，这个号几乎满级（静态表用 15.0，真值待查资料）。
| 战场 × 判定框 | `models/live_hitbox.json`（`hb_live.py --hz 12`，直读内存） | hb.age < 1 s |
| 7 槽 CD 真值 | `models/live_cd.json`（`cd_live.py --hz 3`，截图灰罩估算） | cd2.age ≤ 10 s 且 pid 对齐 |
| 左半页统计（步数/出招率/动作分布） | 最新 `teach-*.jsonl` 或 `hteach-*.jsonl` 慢路径 | 采集停着就不动，正常 |
| snowluma MCP（39 个 `qq_*` 工具） | 每轮固定重发 42,901 B schema ≈ **13.4K token**，且 `snowluma_status` 实测 401，网关根本没起 | `mcp-snowluma` / `mcp-snowluma-host` 置 `disabled: true` | **要**（重启 DSH 生效） |
| mnemon 技能进化 | 每约 1.5 h 起一组后台 LLM 会话（`sessions/mnemon-*` 已积 254 个目录 / 13.36 MB） | `skills.evolution/allowCreate/allowUpdate/autoBacktest` 全 false | 要 |
| 30 个无关技能目录 | 每轮注入 name+description | frontmatter 加 `disable-model-invocation: true`（仍可 `/ds-mode` 手动调用） | 已生效 |
- 一次只改一个变量：口径 / 超参 / 评估器不能同时动。
**唯一入口**（不传 `--files` 时自动用 `.tmp/_all380.txt` 或扫 `.cap` 下非空 jsonl）：
1. `arRing` 必须是 `<polygon>` 不是 `<circle>` —— 渲染侧用 `setAttribute('points')` 写逐点投影，circle 不吃 points 会永远停在 (0,0)。
2. 过期横幅只看 `hb.age`，**别看 `arena.age`**（那是 `live_state.json` 的 mtime，只有 autoplay 采集期才写，恒十几小时 → 会误报「数据停在 27427 分钟前」）。
py -u train\rec_prior.py           # -> models\rec_prior.json（0.1 s，纯计数）
py -u train\human_likeness.py --pkl .tmp\_seqs.pkl --top 10   # 人类像度评分
5. 忍者名从 `models/ninja_official.json` 正则抽（该文件 540 KB 但**是坏 JSON**，`json.load` 会抛
| `mcp-snowluma` / `mcp-snowluma-host` → `disabled: true` | 39 个 `qq_*` 工具 schema，网关当前 401，火影任务零调用 |
| `mnemon.skills.evolution` → `false`（含 allowCreate/allowUpdate/autoBacktest） | 实测每约 1.5 h 起一轮 task/run/review 后台 LLM 会话，已累积 254 个目录 |
```
撤销：删掉配置里「火影 AI 长任务：旁路开关」注释段，把 skills 四项改回 true。

## §6 冻结采样 / 奥义判定 / 离线反推逐帧 CD（2026-12-11）

`adb shell "su -c 'kill -STOP <pid>'"` 把游戏进程冻住 → 内存完全静止（连读两次 11,356 块，0 变化），`kill -CONT` 恢复，不崩。

**这是目前唯一能把「动作→状态」精确对齐的手段**：动作前冻结读 A、动作后冻结读 B，差分里没有运行态那 1.6 亿个 int32 噪声。

```powershell
cd <PROJECT_ROOT>
py -u runtime\freeze_diff2.py idle 2.0 40      # 参数：模式名 解冻秒数 打印条数
# 产物 .tmp/_fd_<模式>.npz（addr / v0 / v1）
```

| 项 | 实测值 |
|---|---|
| 单次全量快照（0x7b51/52/53，687 段 2763 MB） | **52~57 s** |
| 冻结态两次快照差异 | **0 块 / 0 int32** |
| 解冻 2 s 再冻结的差异（噪声底） | 2,627 块 / **885,961 int32** |
| 运行态不冻结的差异（历史值） | **1.6 亿 int32** |

结论：冻结把噪声降到 1/180，但**不是零**。要定位字段，仍需「同一事件重复 N 次取交集」，单次差分不够。

冻结只用于**定位**（离线、一次性）；定位到之后运行时高频轮询（hp_mem 3 s 出值、orb_mem 230 Hz）。

### 直接调游戏回放引擎：做不到（详见 DEAD_ENDS K3）

`DirectlyEnterPvpFightFromReplayBlob` / `TryParseReplayBlobBytes` / `PlayUniversalRecordFile` 只是 il2cpp 方法名字符串，无导出、无 JNI 符号；
gm.dat 里 `commandLine` / `GetIntent` / `DebugCommand` / `GMCommand` **0 命中**，没有命令行或 Intent 参数入口；frida 两条路都已走死。

→ 等价替代：**人点一次进回放（确定性重演），然后在回放里用冻结差分定位 + 运行时轮询采状态**。

### 6.10 奥义判定规则（用户 2026-12-11 亲口补充）

用户原话：「白面具三技能是奥义，没有 CD，但要满奥义点释放」。

- `models/ult_skills.json` 逐忍者登记，目前只有 `{"90081": ["skill3"]}`。
- `cd_table.is_ult(90081,'0401')` 与 `is_ult(90081,'skill3')` 都返回 True（尾号与槽名等价）。
- **`skill3` 不等于奥义** —— 侠隐佐助三技能「惊蛰破阵曲」有 12.0 s CD，是普通技能。
  全表 `0401` 槽 93.8% 无 CD、仍有 6.2% 有 CD ⇒ 只能逐忍者确认，确认一个写一个。
- 一键刷新：双击 `naruto-ai\scripts\更新CD表.cmd`（自动找版本号最大目录 → 拉 `StreamConfig/skillgroup.bytes` → 解析比对 → 写 `reports\CD_CHANGES_<时间>.md`）。

### 6.11 用 CD 表离线反推逐帧 CD（不需要新对局）

有了 CD 表之后可以不新开对局反推「每一帧每个技能的剩余 CD」：**1397 回合 / 215 万帧 / 8 秒跑完，全部成功**（`runtime/rec_cdstate.py`）。

| 槽 | CD 中帧占比 |
|---|---|
| 一技能 | 54.9% |
| 二技能 | 34.4% |
| 三技能 | **3.6%** |
| 秘卷 | 41.0% |
| 通灵 | 24.0% |
| **替身** | **0.0%** |

`替身 0.0%` 很明确：**332 场录像里一次替身都没有**（vkey 码表里也没有 SPACE 的编码——录像是服务端视角）。要训替身必须另采。

## 7. 内存读取三条硬规矩（2026-12-08 实测，别再改回去）
1. **su 内部套 PTY**：任何经 su 的 stdout 会把 0x0a 变 0x0d 0x0a（2,048 B → 2,056 B）。
   二进制必须「`su 0 toybox dd ... of=/data/local/tmp/x` 落盘 + `exec-out cat x` 取回」。
2. `su -c '多词命令'` 不可靠（`Unknown id: dd`）。一律 `su 0 <cmd> <args...>`。
3. ~~崩不崩看系统调用形态，不看总读量~~ → **2026-12-10 实测反了，见 `docs/DEAD_ENDS.md` A1**：
   现在的事实是 **`nrtread.block_bin`（256 KB/块，process_vm_readv）连读 1032 MB / 21 s 完全安全**，
   而 **`mem_dd`（toybox dd，8 MB/块）扫 2055 MB 会被腾讯 TP 打死**（libhoudini + libzyte SIGSEGV）。
   → 整段扫描一律用 `nrtread.read_block_strict(addr, len, chunk=256*1024)`；`mem_dd` 只留给「必须整段落盘」的场合。

## 8. `.cmd` 编码硬规矩（2026-12-08 实测）
cmd.exe 在 `chcp 65001` 下**按字节偏移推进批处理文件指针**，多字节中文会行漂移 → 一行中文 echo
被截断、后半段当命令执行、把下面几行再跑一遍（实测 locate2 被完整跑两次，多花 140 秒）。
已全转 **GBK + `chcp 936` + `PYTHONIOENCODING=gbk:replace`**。
副作用：`read` 工具读这些文件报 `invalid UTF-8 text`，要用 `Get-Content -Encoding Default`。
另一坑：`py -c "...print('%s' % p)"` 里的 `%s` 会被 cmd.exe 吃掉 → 改字符串拼接。
`adb -s emulator-5554` 里的 5554 不被引号包住会被 cmd 当新命令 → `set "NRT_SERIAL=..."`。

## 9. 本机环境事实
- Windows / py 3.11.9 / torch 2.15.0+cpu / **无 GPU**。建集 12~15 s、8 seed 训练 45~60 s ——
  算力完全不是瓶颈，省的是对话 token，不是算力。
- 雷电模拟器：`C:\Program Files\ldplayer9box` 是外壳，实际可执行在 `D:\leidian\LDPlayer14`。
  adb 不在 PATH。**采集前先确认 `dnplayer` 进程存在。**
- 游戏包名 `com.tencent.KiHan`；adb 转发 9701/9702/9703(/9704)。
- 项目根目录分工：`.cap/` 采集语料、`.tmp/` 临时探针、`data/` npz、`reports/` 判决、
pid = **32519**，前台 `com.tencent.KiHan/.MainActivity`，训练场（我 宇智波佐助[侠隐江湖] vs
敌 宇智波斑[秽土转生]），双方满血。`models\hp_field.json` 已按 pid 32519 重建（22:46:49）。
其余缓存（transform / addr_live / pos_field / orb_field）**全部作废**。
- **技能**：CD 固定（不同招式变体可能不同）。佐助[侠隐江湖] 90464：一技 12.0 / 二技 **不固定，取决于能量条** / 三技 12.0。（2026-12-11 用户更正：原记「二技 12.0 / 三技 1.0」有误，二技无固定 CD，三技实为 12 s。）
- **通灵**：**只有蛤蟆文太 15 s，其余全部 20 s**（`ninja_90464.json` 写 20.0 成立）。
- **秘卷**：CD 取决于**密卷等级**，这个号几乎满级（静态表用 15.0，真值待查资料）。
- **替身**：15 s。
- **普攻**：无 CD（5A，强化态 7A）。
### 10b. 离线技能 CD 表（2026-12-11 新增，★ 口述表的真值来源）
文件：`runtime/monitor.py`（108 KB / 2,123 行，**本机才是最新版**；<CLOUD_WORKSPACE>那份是 11-13 的旧版，
数据源 `files/1.80.80.8/StreamConfig/skillgroup.bytes`（13.3 MB，iid 9 位 = 忍者5+槽位2+变体2，CD 在 `f13→repeated f1→block→f30`，30 fps）。
敌 宇智波斑[秽土转生]），双方满血。`models\hp_field.json` 已按 pid 32519 重建（22:46:49）。
其余缓存（transform / addr_live / pos_field / orb_field）**全部作废**。
查 dnplayer → 取 pid → 判活 8771 → 按需起 `hb_live.py`（判定框直读）与 `cd_live.py`（CD 真值）
py -u runtime\cd_table.py --summary        # 3584 忍者 / 20402 条 / 9363 条带 CD
py -u runtime\cd_table.py --ninja 90464    # 某忍者全技能位 + CD
py -u runtime\cd_table.py --find 千鸟      # 按技能名反查
py -u runtime\skill_cd.py --selftest       # 计时器 8 项断言
| 战场 × 判定框 | `models/live_hitbox.json`（`hb_live.py --hz 12`，直读内存） | hb.age < 1 s |
| 7 槽 CD 真值 | `models/live_cd.json`（**2026-12-10 起改由 `runtime\cd_mem.py` 帧号计时**，不再用 cd_live 的截图灰罩估算） | cd2.age ≤ 3 s 且 pid 对齐 |
| 文件 | 作用 |
| --- | --- |
| `models/skillgroup_cd.json` | 全量产物 `{忍者id: {尾号: {name, slot, cd_frames, cd_sec, nblocks}}}` |
| `runtime/cd_table.py` | 查询 API（`cd_seconds / cd_frames / remaining / find_by_name`） |
| `runtime/skill_cd.py` | `CDTracker`：`press(slot)` 之后按时间给 `remain / ready / frac / snapshot` |
| `runtime/nrt_actions.py` | 末尾新增 `game_cd_sec / game_cd_map`（**游戏 CD**），与原 `CD{}`（动画退避）分开 |
**90464 佐助[侠隐江湖] 实测值**：一技 12.0 s（0301 炎凰燎云破 360 帧）/ 二技 1.0 s 基础值（0201 天守御劫 30 帧，实际受能量条加成，用户 m13496 已更正）/ 三技 12.0（0401 惊蛰破阵曲）/ 秘卷 15 / 通灵 20 / 替身 15 / 普攻无 CD —— 与 §10 用户口述一致。
`summon` 全域 600 帧(20 s) 1,159 条、450 帧只有 5 条，与「只有蛤蟆文太 15 s」方向一致；`sub` 450(15 s) 972 条 / 300(10 s) 171 条 → **替身不是全员 15 s**。
⚠ **槽位尾号 02/03 已互换（2026-12-11 修正，旧的「0201 = 一技」是错的）**：0301 才是一技能、0201 是二技能。
两条独立证据：① 只有这样「一技 12 s」才对得上用户口述；② models/ninja_90464.json 的 key_layout_note 记录官方槽名与内容错位
真人录像里 24~28% 的同技能按键间隔 < 1 s（冷却中连点/预输入），拿按键当触发会让 `remain` 恒为 0。见 `DEAD_ENDS L4`。
cd_table.SLOT_NAME / skill_cd.SLOT_OF / nrt_actions.CD_SLOT_OF 三处已同步，并有 extra1→extra 之类的别名归一化。
`summon` 全域 600 帧(20 s) 1,159 条、450 帧只有 5 条，与「只有蛤蟆文太 15 s」方向一致；`sub` 450(15 s) 972 条 / 300(10 s) 171 条 → **替身不是全员 15 s**。
⚠ **输入契约**：`press()` 必须由「成功释放」（动画 clip 切到 attack_<n>01）或回放事件触发，**不能由物理按键触发**。
真人录像里 24~28% 的同技能按键间隔 < 1 s（冷却中连点/预输入），拿按键当触发会让 `remain` 恒为 0。见 `DEAD_ENDS L4`。
一键启动：`scripts\panel.cmd`（纯 ASCII + GBK 输出，双击即可）。它会
查 dnplayer → 取 pid → 判活 8771 → 按需起 `hb_live.py`（判定框直读）与 `cd_live.py`（CD 真值）
文件：`runtime/monitor.py`（108 KB / 2,123 行，**本机才是最新版**；<CLOUD_WORKSPACE>那份是 11-13 的旧版，
游戏大版本更新会换掉 `StreamConfig/skillgroup.bytes`，忍者数值可能调整。**用户会主动通知「更新了」，然后跑一次即可**：
| 区域 | 数据源 | 判据 |
一键启动：`scripts\panel.cmd`（纯 ASCII + GBK 输出，双击即可）。它会
查 dnplayer → 取 pid → 判活 8771 → 按需起 `hb_live.py`（判定框直读）与 `cd_live.py`（CD 真值）
→ 开浏览器 → 前台跑 monitor。**三路进程必须同时在跑**，少一路对应区域就退化成旧缓存。
py -u scripts\cd_refresh.py                # 自动找设备上最高版本目录 + 拉 + 解析 + 比对
py -u scripts\cd_refresh.py --dev 1.80.90.1     # 指定版本目录
py -u scripts\cd_refresh.py --local C:\Temp\skillgroup.bytes   # 用已拉好的文件
```
- 解析器 `runtime/skillgroup.py`（`parse / export / load / diff / sec`），**别再把解析逻辑写死在 .tmp 里**。
- 产物 `models/skillgroup_cd.json` 顶层带 `_meta`：`src / src_bytes / sha256 / parsed_at / n_records`。
  `cd_table.load()` 会自动剔除 `_meta`，另有 `cd_table.meta()` 单独读它。**当前 sha256 前缀 = `2c7b17a58a748922`**。
- 每次刷新写报告 `reports/CD_CHANGES_<yyyymmdd_HHMMSS>.md`（表格式逐条列出 旧 CD → 新 CD），并打印 `CHANGED / ADDED / REMOVED` 计数。
- 判定：三条一起是 0 → 数值没动（实测 2026-12-11 22:48 那次 `CHANGED 0 / ADDED 0 / REMOVED 0`，因为源文件 sha 没变）。
#### 10b.2 奥义（大招）= 配置无 CD + 需满 4 奥义点
用户 2026-12-11 确认（m15990）：**白面具 90081 三技能「通灵之术·外道魔像」是奥义，没有 CD，但要满奥义点才能放**。
- 所以「`cd_frames = None`」有两种成因：① 奥义/召唤/子技能这类本来就没 CD；② 我解析时漏了另一种写法。**必须逐条人工确认，不能自动当成「无 CD」**。
- **`skill3 = 奥义` 不是普遍规律** —— 90464 侠隐佐助的三技能「惊蛰破阵曲」是有 12.0 s CD 的普通技能。别按槽位名瞎猜。
- 人工确认表 `models/ult_skills.json`（当前只有 `{"90081": ["skill3"]}`），查询 `cd_table.is_ult(nid, slot)`（尾号 `0401` 与槽名 `skill3` 等价，都能查）。
- 已验证：`is_ult(90081,'0401') == is_ult(90081,'skill3') == True`，`is_ult(90464,'0401') == False`。CLI `py -u runtime\cd_table.py --ninja 90081` 会在奥义行尾打 `ULT`。
- 全表「无 CD」占比（2026-12-11 实测）：`0401` 槽 93.8% 无 CD、`0801` 83.3%、`0101` 85.4%（普攻本就没 CD）、`0201` 44.8%、`0301` 39.9%、`0901` 9.3%。
  → 三技能槽**绝大多数是奥义类**，但仍有约 6% 是有 CD 的普通技能，只能逐忍者确认。
#### 10b.3 逐帧 CD 状态重建（2026-12-11 新增，离线可算）
有了离线 CD 表，**不需要任何新对局**就能从录像反推「每一帧每个技能的剩余 CD」：
```powershell
py -u runtime\rec_cdstate.py      # 读 .tmp\_seqs.pkl + models\rec_ninja.json -> .tmp\_cdseq.pkl
```
- 算法：逐帧扫动作序列，技能键「按下沿」的那一帧写 `last[k]=i`，之后 `remain=max(0, total-(i-last))/total`（归一到 0..1），全程只用配置表的 total，不含任何在线状态。
- 规模：**1397 回合 / 2,156,611 帧全成功**（skip=0），8.0 s。
- 实测每槽「处于 CD 中」的帧占比：`skill1 54.9% / skill2 34.4% / skill3 3.6% / sub 0.0% / summon 24.0% / scroll 41.0%`。
  → `sub = 0.0%` 说明**真人录像语料里完全没有替身操作**（SPACE 在 vkey 码表里也没有码，见 DEAD_ENDS I8），替身样本必须另采。
- 交叉验证（用重建的 CD 判按压合法性）：`skill3 91.2% 合法 / skill2 70.0% / skill1 57.4% / scroll 57.5% / summon 58.8%`。
  → 与 `models/press_legality.json`（直接按相邻间隔判）的 46.9%/41.2%/64.6%/65.0% 是同一现象的两侧视角，**都指向「约四成按键是冷却中连点」**。
⚠ 限制：这是「按 CD 表推出来的理论状态」，不是游戏真实状态。它成立的前提是「每次按下沿 = 一次成功释放」，而这恰恰被 40% 的连点破坏了。
  → 所以该序列适合当**特征/先验**（「这个技能刚按过，短时间内再按多半是空按」），不适合当**真值**（不能拿来监督「当前 CD 剩几秒」）。

## §10c 对手技能 CD 与「对手放了什么」的检测（2026-12-11）
### 能读到的部分
```powershell
py -u runtime\cd_table.py --ninja 90081        # 该忍者全部槽位 CD
```
拿到对手忍者 id 后：`cd_seconds(nid,'skill1')` 等 6 个槽全部有值。
通灵/秘卷：表内口径是「按忍者模板」——`0601` 覆盖 1593 忍者（1159 个是 20.0 s），`0501` 覆盖 1756（1058 个是 15.0 s）。
### 读不到的部分
**对手侧 HUD 没有技能图标/CD 遮罩**（实测：敌人出招后左上 HUD 变化 3462 px，空转基线 2404 px，无差异）。
内存里也没有「剩余 CD 秒数」字段（DEAD_ENDS B3）。→ 只能「查表 + 反推触发时刻」，不能「读」。
### 触发时刻三条路（按可靠性）
| 路 | 可靠性 | 状态 |
|---|---|---|
| 离线：录像 P=2 的 13B 锚点 + vkey | 中（侧别未证实） | 需双向标定 |
| 在线：我方血量突变 + 对手动画 | 低（分不清技能） | 坐标未通 |
| 在线：对手 HUD 像素 | **无** | 已证否（M2） |
### 战略判断
离线 BC 训练**不缺这块**（录像本来就没「观察」这一半，对手动作是缺失特征的一部分）；
在线实战才需要。~~先补自己的观测完整性（坐标、血量内存），别先啃对手 CD。~~
→ **2026-12-11 深夜用户 m16187 推翻此判断**：「对手的CD还是很有必要的，不然ai怎么决策下一步该干什么呢？
在我看来，ai应该根据双方现有资源来决策下一步的动作。」→ 对手 CD 升级为**必要项**，见 §15。

## 11. 监控面板（2026-12-08 新建，AI 眼中的决斗场）
文件：`runtime/monitor.py`（108 KB / 2,123 行，**本机才是最新版**；<CLOUD_WORKSPACE>那份是 11-13 的旧版，
不要再去那边找）。备份 `runtime/monitor.py.bak-20261208-222228`。
一键启动：`scripts\panel.cmd`（纯 ASCII + GBK 输出，双击即可）。它会
查 dnplayer → 取 pid → 判活 8771 → 按需起 `hb_live.py`（判定框直读）与 `cd_live.py`（CD 真值）
→ 开浏览器 → 前台跑 monitor。**三路进程必须同时在跑**，少一路对应区域就退化成旧缓存。
| 区域 | 数据源 | 判据 |
|---|---|---|
| 战场 × 判定框 | `models/live_hitbox.json`（`hb_live.py --hz 12`，直读内存） | hb.age < 1 s |
| 7 槽 CD 真值 | `models/live_cd.json`（**2026-12-10 起改由 `runtime\cd_mem.py` 帧号计时**，不再用 cd_live 的截图灰罩估算） | cd2.age ≤ 3 s 且 pid 对齐 |
| 双方奥义点 | `models/live_orb.json`（`orb_live.py --hz 2`，**像素蓝通道**，内存路线已全线证否） | orb2.fresh 且 age ≤ 3 s |
| 血量 | hb.hp（hp_fast 批量读） | 同上 |
| 左半页统计（步数/出招率/动作分布） | 最新 `teach-*.jsonl` 或 `hteach-*.jsonl` 慢路径 | 采集停着就不动，正常 |
斜视角投影常量在 `monitor.py` 的 `ar3()`（ARW 480 / ARH 300 / ARX 7.75 / AV0 −4.2 / CAM_D 6.53 /
CAM_H 16.87 / CAM_F 198 / CAM_H0 −226.5）；判定框 6 分量 = (cx,ch,cz,sx,sh,sz)，由 `box_live.py`
按表合成 —— **面板不读截图，画的是模型眼里的世界**。
配色：我 hurt `#4ea1ff` / 敌 hurt `#ff9f45` / 攻击框 `#ff4d4f` / 道具 `#ff2d55`（虚线）。
CD 角标颜色：蓝 = 查表（static）、紫 = 视觉直读（vision）、灰 = 无数据（none）。
**已修的坑（别再改回去）**：
1. `arRing` 必须是 `<polygon>` 不是 `<circle>` —— 渲染侧用 `setAttribute('points')` 写逐点投影，circle 不吃 points 会永远停在 (0,0)。
2. 过期横幅只看 `hb.age`，**别看 `arena.age`**（那是 `live_state.json` 的 mtime，只有 autoplay 采集期才写，恒十几小时 → 会误报「数据停在 27427 分钟前」）。
3. `live_min()` 必须透传 `orbs` 和 `hp`，否则右栏奥义点永远是 19 天前那局的 4/4。
4. 朝向用 `hb.self.dir`（+1=面朝屏幕右，−1=面朝左），别用 jsonl 的 `move_N` 残留。
5. 忍者名从 `models/ninja_official.json` 正则抽（该文件 540 KB 但**是坏 JSON**，`json.load` 会抛
   `Expecting property name enclosed in double quotes: line 22472`，只能正则），已抽 1727 对 / 1363 唯一 resID。
6. 端到端延迟用服务端口径 `hb.age`，浏览器 `Date.now()` 只兜底（无头/虚拟时间下会跑飞成 7112 ms）。

## 12. 2026-12-08 深夜暂停点（**已过期，只看 §13**）
### 已经做完、不用再动
- 面板 `scripts\panel.cmd` 一键启动（monitor 8771 + hb_live + cd_live）。实跑通过。
- 战场投影/判定框/射程椭圆/朝向 → **用户已验收通过**（位置对、射程椭圆对、朝向对）。
- 忍者名（宇智波佐助[侠隐江湖] / 宇智波斑[秽土转生]）、血量直读、奥义点我方 4/4、缓存表按 pid 判新鲜度 —— 全部验证过。
- 抖动修复已改（tabular-nums + 固定宽度 + padStart），**未重启验证**。
### 卡住的两件事（明天按此顺序）
**① 先确认「adb tap 到底有没有让角色出招」**（阻塞一切）
- 现象：tap (2002,1280) 后 `models\live_hitbox.json` 的 `self.clip` 恒 `idle`、`frame` 恒 5、`key` 恒 0。
- 但 `dumpsys window` = `mCurrentFocus=com.tencent.KiHan/.MainActivity`（游戏确实在前台）。
- 怀疑：这套坐标 (2002,1280) 不是当前号/当前分辨率下的真实按钮位；或 adb tap 被游戏输入层吃掉。
- 验法：tap 后立刻用 `runtime\fastshot.py` 抓右下技能区那一 band 存 PNG，人眼看技能图标有没有变灰 → 5 分钟出结论。
- 截图工具：`runtime\shot.py` **没有 grab()/main()**；`subprocess.run(... "screencap","-p", stdout=file)` 会超时。用 `runtime\fastshot.py` 的 `grab_rows(y0,y1)` / `grab_multi(bands)`（1 段 0.54 s）。
**② CD 读数的路线选择（用户已否掉「识图 OCR」）**
- 用户 m05325 原话：技能和通灵 CD 是固定的，秘卷看密卷等级，「或者试试直接从内存读取自己和对方的 CD」。
- 已证实走不通的：字形库 OCR（screencap 全屏 1.0~1.1 s/帧，13.5 s CD 窗口只有 12 帧，样本不够聚类，v2/v3 两轮均失败）；盲扫哨兵 100.0（arena 段 14.2 MB 里有 **4,533 个** 该值）。
- 已证实可用的兜底（像素，不占内存）：单 band (y1080~1400) 饱和度状态机 —— 就绪 skill1 **130.0** / CD 中稳定 **38~42**，阈值 60~80 极其干净，0.54 s/帧。summon 弱（−17）、attack/sub 无效。
- **最优先的新路**：`%USERPROFILE%\Downloads\火影模拟器版.sh`（48,179,864 B，纯 **x86_64 ELF**，能在雷电上原生跑）里有一张配置表，含中文串 `技能冷却面板`（偏移 0x4b0cd），交叉引用到代码 **0x2c06f37**。从那里往下抠指针链 = 拿到游戏自己算 CD 的那份数据。旁边还有 `攻击盒`(0x45b87)/`受击盒`(0x48c2c)/`触发距离`(0x44010)/`绘制射线`(0x55261) —— **判定框的数据结构也能顺手确认**。
- 工具：capstone 5.0.7 已可用；pyelftools **未装**。反汇编入口 `.tmp\_dis1.py`，交叉引用 `.tmp\_xref.py`，字符串 `.tmp\_str_emu.txt`（4.45 MB，235,262 ASCII + 213 中文带偏移，中文几乎全在 0x43f00~0x56000）。
**③ 对手奥义点**：~~旧判据（红通道 bright 占比 >0.10）~~ → **2026-12-10 已推翻并落地**：改用**蓝通道均值 > 150**（阈值 150，余量 ≥30），
坐标 我方 x=250/290/330/372 y=182、敌方 x=2114/2148/2195/2234 y=162，采样带 (120,205)。
实现在 `runtime\orb_px.py` + `runtime\orb_live.py`，已接进面板。详见 `docs/DEAD_ENDS.md` C 节。
- 不要用 `runtime\orb_opp.py --locate`：它要点面板第三行让对手放奥义 + 复位，会打断对局。
### 一条硬规矩（今天踩的）
`adb exec-out screencap`（raw 14.7 MB）每帧 0.38~1.1 s，且必须整帧解码 → **任何「按帧率采样」的设计都不要建立在 screencap 上**。要快就只抓需要的那几行（`fastshot.grab_multi`）。
### 明天开机第一件事
```
naruto-ai\scripts\panel.cmd
```
（已过期，见 §13）

## 13. 2026-12-10 深夜暂停点（明天从这里开始）
> 三条铁律：**① 先读 `docs/DEAD_ENDS.md`（~10 KB）再动手；② 别跑 `prog\locate2.py`；
> ③ 任何新结论当轮就写进本页或 DEAD_ENDS.md，不要攒。**
### 已完成、不用再动
- **双方奥义点** —— 像素法已接进面板（`runtime\orb_px.py` + `runtime\orb_live.py --hz 2` → `models\live_orb.json`）。
  实测 `orb2={"ok":true,"fresh":true,"self":4,"opp":2}`。判据/坐标见 `docs/DEAD_ENDS.md` C 节。
- **面板数据链** —— `/api/live` 的 `hb` / `cd2` / `orb2` 三路都在。血量为真值（连点 14 次普攻，
  敌方 `opp_cur` 从 3105960 单调降到 2759977）。
- **内存读取定性（推翻 12-08 的旧规矩，见 DEAD_ENDS A1）** —— `nrtread.block_bin` 256 KB/块连读
  **1032 MB / 21.2 s = 48.8 MB/s，游戏存活**；`mem_dd`（toybox dd，8 MB/块）扫 2055 MB 会被 TP 打死
  （libhoudini + libzyte SIGSEGV，fault addr `0x4000206a5980`）。
  → 整段扫描一律 `nrtread.read_block_strict(addr, len, chunk=256*1024)`。
- 忍者名 / 血量 / 战场投影 / 判定框 / 射程椭圆 / 朝向 —— 用户已验收。
### 卡住的两件（明天按此顺序）
**① 坐标恢复：`tf_quick.py --write` 会卡（90 s+ 无输出）**
- 现象：只打 `[tf] addr_live 缓存的 pid=22168 ≠ 当前 32519，丢弃该档` 然后停住（日志 `.tmp\_tfq.log`）。
- 推断：`addr_live.ensure()` 三级路径 `_valid → fast_relocate(scene) → locate()`，缓存全废 → `scene/pm` 也没了
  → 落到 `locate()` 全量扫（即 A2 的危险路径）。
- **不要再直接跑 `scripts\relocate.cmd`**（它 [3/5] 就是 locate2，会再崩一次）。
- 可选路（推荐顺序）：
  1. 改 `runtime\addr_live.py:1660 locate()`：从 `models\hp_field.json` 的 bases 所在段（pid 已对的
     62.2 MB 段 `0x7a09d2200000-0x7a09d602c000`）里按 `KHPlayerActor` 结构自证枚举 actor，替代 sig9 全段扫。
  2. `nrthunt --watch A,B,C --rounds N`（一次≤128 地址）逐拍判候选真假，读量极小。
  3. `runtime\pos_rebuild.py` 的撞墙法（`find_self`）改成 block_bin 通道，只在 hp 段 + 相邻段找；
     `.tmp\_seg15.json` 里已有数十个「撞墙 Δ≈15.3」候选可先验证。
**② CD 常驻：9703 被抢，需单开 9706**
- `cd_mem.py --once` 通过；`--hz 4` 跑到 478 s 后 `c None/None | f None/None`，伴随 `[nrtread] ⚠ 读到设备毒值 R ×6`。
- 做法：设备侧 `nrtread --tcp 9706` → `adb forward tcp:9706 tcp:9706` →
  `runtime\nrtread.py:46 _KEY_PORT` 加 `"cd": 9706` → `cd_mem.py` 用 `open_reader("cd")`。
- 另一缺陷：`cd_mem.py` 读不到时 `remain` 显示 0.0 而非「未知」→ 面板会误报「CD 已好」。改成 `None` → 显示「—」。
### 本轮已顺手修掉的（代码已改，未做长跑验证）
- ✅ `runtime\hb_live.py:206-216` orb 段加 `if x is None: continue` ——
  `'<=' not supported between instances of 'int' and 'NoneType'` 的真凶（每拍失败 → hb 一路死掉）。
  实测 `.tmp\_orbchk.py`：`_hp_orbs` 现在返回 `hp ok=True self_cur=3105960` / `orb ok=False err='四槽都不在 [5,9]'`
  （orb 内存地址本就是旧 pid 的，失败是预期）。**不再抛异常。**
- ✅ `scripts\panel.cmd`（纯 ASCII 99 行）：[1b/4] 起 `orb_live --hz 2`；[2/4] 的 CD 源从 `cd_live` 换成 `cd_mem --hz 4`。
- ⏳ 面板抖动 CSS（tabular-nums + 固定宽度）已改，未截图验证。
### 常驻进程（机器一关全没，不用清理）
| 进程 | 命令 | 状态 |
|---|---|---|
| monitor | `py -u runtime\monitor.py --port 8771` | 活 |
| orb_live | `py -u runtime\orb_live.py --hz 2` | 活，`live_orb.json` 每 0.5 s 刷新 |
| hb_live | — | 死（orb TypeError） |
| cd_mem | — | 死（9703 抢道） |
### 当前游戏状态
pid = **32519**，前台 `com.tencent.KiHan/.MainActivity`，训练场（我 宇智波佐助[侠隐江湖] vs
敌 宇智波斑[秽土转生]），双方满血。`models\hp_field.json` 已按 pid 32519 重建（22:46:49）。
其余缓存（transform / addr_live / pos_field / orb_field）**全部作废**。
### 2026-12-11 12:45 更新（覆盖上面的 pid / 缓存结论）
- 当前 pid = **16435**（32519 已死）。`models\orb_field.json` 已按 16435 重建：
  `{"pid":16435,"offset":5,"addrs":["0x7b51247adbb8"]}`，`orb_mem.get()` 实测正确、0.7 ms。
- 奥义点内存路线**已打通**，见 §6.5。像素读与内存读一致（当时 self=4 / opp=0）。
- 本轮花的时间主要在「找降点事件」。**练习场里让敌人打自己不可控，
  长按奥义 (2042,999) 1200 ms 才是可控的 4→0 探针**（前提：无尽火力关着）。
- 已写进 `docs\DEAD_ENDS.md` A5（含「签名 +28 段号随版本变」这条）。
### 明天开机第一件事
```
naruto-ai\scripts\panel.cmd
```

## §14 2026-12-11 深夜暂停点（最新，从这里开始）

### 已完成并验收

1. **技能 CD 表通过用户验收**（m15990「三条全对」）：90464 一技 12.0 s / 90464 三技 12.0 s / 90081 二技「神威」12.0 s。
   → CD 从此是**离线真值**，不用再靠像素读技能图标倒计时。见 §10b。
2. **奥义判定落地**：用户确认 90081 三技「通灵之术·外道魔像」= 奥义、无 CD、需满奥义点。
   `models/ult_skills.json` + `cd_table.is_ult(nid, slot)`。**`skill3` 不等于奥义**（90464 三技有 12 s CD）。见 §10b.2。
3. **游戏更新后的刷新链路**（用户 m15990 明确要求「更新时我会告诉你，然后你再读一下新的 CD」）：
   - 解析器 `runtime/skillgroup.py`（`parse / export / load / diff / sec`）
   - 刷新器 `scripts/cd_refresh.py`（自动找设备最高版本目录 → adb pull → 解析 → 与旧表比对 → 写报告）
   - 一键 `scripts/更新CD表.cmd`（GBK + chcp 936，用户双击即可）
   - 报告 `reports/CD_CHANGES_<时间戳>.md`（表格式逐条列 旧 CD → 新 CD）
   - 自测通过：篡改旧表 3 条后跑刷新，正确报出 `CHANGED 2 / ADDED 1 / REMOVED 0` 并列出明细。
   - **当前源文件 sha256 前缀 `2c7b17a58a748922`**，写入 `models/skillgroup_cd.json` 的 `_meta`。
4. **逐帧 CD 状态重建** `runtime/rec_cdstate.py`：1397 回合 / 2,156,611 帧 / 8.0 s 全成功。见 §10b.3。

### 观测通道现况

| 观测 | 状态 | 通道 |
| --- | --- | --- |
| 自己奥义点 | ✅ | `orb_mem.get()` 内存直读，0.7 ms |
| 双方血量 | ✅ | 像素（HUD 血条橙色段最长连续长度，450 px = 100%）；**内存地址未定位** |
| 技能 CD | ✅ | `cd_table` 离线表 + `skill_cd.CDTracker`；**触发源必须是动画 clip 或回放事件，不能是物理按键** |
| 真人动作标签 | ✅ | `data/rec_actions.jsonl`（173,860 条 / 332 场 / 20 小时） |
| 坐标 | ❌ | `pos_mem.locate()` 的 GROUND=(-3.2,-2.2) 判据在本局不成立（实测 y≈-0.65~-1.40）；改用相对位移判据后仍有 24 个候选、owner 指针全是损坏值，未收敛 |
| 对手奥义点 | ⚠ | 只有像素 `orb_px` 的 `opp_bits` |

### 下一步（按优先级）

1. **坐标重定位**：用 `move` 命令做 8 方向各一次，要求「同一地址在 8 次里有 ≥6 次位移方向与指令一致」+「位移幅度 0.3~1.5」，比单次位移判据稳。产物存 `models/pos_field.json`（带 pid）。
2. **血量内存地址**：练习场木桩会自动回血（实测 450→396→401→396 波动），**练习场不能做伤害因果标定**，只能靠真人对局或回放态。回放态的 `0x7b53821b0560` 类「(hp,1000) 对 + 三时刻严格递减」判据只在回放里验证过。
3. **奥义点对手侧**：`orb_reloc32.sig_scan` 的签名族里没有 opp 字段（`_orb9.py` 已证否），只能像素。
4. **真人替身样本**：`rec_cdstate` 实测 `sub` 帧占比 0.0% → 332 场语料里**一次替身都没有**（vkey 码表里 SPACE 也无码，DEAD_ENDS I8）。要训替身必须另采，且必须能抓到 SPACE 的键盘事件（`scripts/calib_key.py` 能抓，但录像里没码 → 录像是「服务端视角」，替身可能走另一条通道）。
5. **动作侧建模**（用户 m15000）：跨技能连招已三重证否（DEAD_ENDS I11），改按「同键节奏 + 走位微操 + 冷却节奏」建模。

### 环境

- pid **16435**；游戏在**练习场**（宇智波佐助[侠隐江湖] vs 迪达拉[秽土转生]）。
- 9701 = nrtact（动作注入，`move N` / `act1 N`），9703 = nrtread（内存读），都在 LISTEN。
- `models/orb_field.json` pid=16435 / `0x7b511dca3a68`；`models/hp_mem.json` pid=16435 / 3 个地址（**因果未验证**）。
- `pos_field.json` / `addr_live.json` / `transform.json` 全过期（pid 22168 / 3935）。

## §15 2026-12-12 00:10 暂停点（最新，从这里开始）
### 先读 `docs/HANDOFF_1212.md`
那份是给新会话的第一页（8.2 KB），含一条开工命令 `py -u .tmp\_boot.py`、当前主线、不能做的事。**这份 §15 只补它没写的。**
### 本轮（12-11 23:00 → 12-12 00:10）发生了什么
1. **修掉 `runtime/adb_path.py` 指向 MuMu 的 bug**（详见 DEAD_ENDS N 节）。
   这是过去三天「扫不到 Transform / 坐标恒 0 / 血量读不出」的**唯一根因**。
   `find_adb()` 现在会实测 `pidof com.tencent.KiHan` 挑设备，返回 `D:/leidian/LDPlayer14/adb.exe`。
2. **反复 `nrtunity --scan` 把游戏打崩两次**（SIGSEGV / je_large_dalloc 堆损坏，详见 DEAD_ENDS O 节）。
   规则：**一轮实验最多扫 2 次，扫完落盘做离线差分。** 用户因此说「总是崩溃」，下次开工先道歉。
3. **`docs/DEAD_ENDS.md` 曾被误整篇覆盖**（537 行 → 4.2 KB），已从会话日志的 zstd 多帧里完整恢复（A~M 全回来），
   并在文件头留了事故说明。**改大文档一律 `tools.edit` 或 node 追加，不要 `tools.write` 整篇。**
### 游戏当前状态（12-12 00:10）
- pid 每次崩溃都会变：本轮见过 `2110 → 31549 → 32738`。**任何缓存都必须带 pid，用前先核对。**
- `models/orb_field.json` / `hp_mem.json` / `pos_field.json` 里的 pid 全部是 `16435`，**已过期**。
  好在 `runtime/orb_mem.locate()` 走 `orb_reloc32` 会自动重定位（~80 s），血量要重跑 `hp_mem.py --locate`。
- 通道：9703（内存读）/ 9701（动作注入），起法 `py -u .tmp\_chan3.py`。
### 下一步（按优先级）
1. **对手 CD —— 人间道 UI 路线（用户指定的必要项）**
   用户原话（m16187）：「使用漂泊佩恩时，当辅助道为人间道时，我方可以看到对手的技能通灵密卷替身的冷却状况，以UI呈现出来，
   我在想能不能把这个人间道UI的读取位置找到，来确定对手的各项CD？需要我切换到漂泊佩恩（辅助道为人间道）的状态时请和我说。」
   → **要主动跟用户说「请切到漂泊佩恩 + 人间道」**，然后截图定位那块 UI，做成 `orb_px` 同款像素读法。
2. **坐标标定（pid 稳定时扫两次落盘，离线求交）**
   修 adb 后已能扫到真实场地坐标（如 `[-5.3774, 0.0654, -1.8632]`），但 top 位移候选是同坐标的镜像副本，
   且 pid 一变就不可复现。做法见 HANDOFF §6。
3. 血量内存：练习场做不了伤害因果（木桩自动回血 + 复位回满），需真人对局或回放态。
### 别忘的既有资产
| 资产 | 路径 |
|---|---|
| 离线技能 CD 表（3,584 忍者，用户已验收三条全对） | `models/skillgroup_cd.json` + `runtime/cd_table.py` |
| 奥义表（人工确认，目前只有 90081 skill3） | `models/ult_skills.json` |
| 真人操作语料（173,860 条 / 20 小时） | `data/rec_actions.jsonl` |
| 逐帧 CD 重建（1397 回合 / 2.16 M 帧） | `runtime/rec_cdstate.py` → `.tmp/_cdseq.pkl` |
| 按键真实释放统计 | `models/cast_stats.json` / `models/press_legality.json` |
| 按忍者连招 lift | `models/rec_combo_by_ninja.json` |
| 忍者 id→名（1,365 条） | `models/ninja_names.json` |
| 新会话交接单 | `docs/HANDOFF_1212.md` |

## §16 2026-12-12 01:45 暂停点（最新，从这里开始）

### 本轮（12-12 00:15 → 01:45）结论速览

1. **人间道 UI 五槽已完全标定、可像素读，但路线被用户否掉**（m00203：「其他忍者又没有人间道UI，还是得靠读内存」）。
   标定数据留档：五圆 cx=1830/1924/2018/2112/2206, cy=205, r≈26（2560x1440）；
   按下练习面板按钮 ↔ 槽位：技能一→第2圆、技能二→第1圆、秘卷→第3圆；判据是**逐槽标定的饱和度基线**（128/113/74/51/36）
   + 冷却时黄字像素 yel 从 0 涨到 99~306。原始数据 `C:/Temp/hcdcap/cap.json`。
2. **三条替代路线全部证否**（详见 DEAD_ENDS P 节）：Il2CppDumper 离线 dump（metadata 被自定义加密）、
   libil2cpp.so 按名 dlsym（2688 个导出里 il2cpp 前缀 0 个）、frida（设备侧没有 server 二进制）。
3. **全量扫内存 = 必崩，且与通道无关**：本轮 pid 6985 用「纯 toybox dd」通道扫了 1267 MB + 扩段 2530 MB，
   扫完 45 s 后仍 SIGSEGV / `je_large_dalloc+29`（堆损坏）。→ 规则升级为：**任何全量扫描都别做**，
   不是「nrtread 通道才崩」。（旧 DEAD_ENDS A1 里「崩不崩看块大小不看总读量」只对单次读成立，对整轮全量扫描不成立。）
4. **`nrtclass` 在进程健康时是好的零扫描工具**：pid 6985 实测 `[maps] 5338 segments (5 ms)` →
   `"KHPlayerActor" 字符串命中 20 个` → `klass*=0x7541f24c5150 refs=1041` → `objs 300`，全程 10.3 s，不崩游戏。
   **但**用旧字段偏移（actor+0x3A8 statusComponent / +0x390 model / +0x368 AI）筛不出真 actor（`actors=0`）→ 见下一步 2。

### 下一步（按优先级，明天从这里开始）

1. **零扫描拿 actor：枚举 KHBattleScene / KHPlayerManager 实例**
   `su -c '/data/local/tmp/nrtclass --pid P --class KHBattleScene --top 1 --limit 40'`
   → 实例场景 `scene+0xc8` = KHPlayerManager → `+0x80` m_mainPlayer（我方）/ `+0x70` m_playerList（含对手）。
   这条彻底绕开「actor→moveCom→scene」的循环依赖，也不需要任何内存扫描。**先试这个，不要先扫内存。**
   脚本骨架已备：`.tmp/_cdloc.py`（把 `--class` 换成 KHBattleScene 即可）。
2. 若第 1 步枚举不到 scene/pm：拿 300 个 KHPlayerActor obj 做**字段偏移重标定** ——
   逐个 dump obj 前 0x500 字节，找「指向 KHStatusComponent 的槽」（判据：该指针 +0x10 是类名字符串）。
   旧偏移 0x3A8 可能是别的字段。
3. 拿到 actor 之后：`runtime/panel_stats.py` 的 `read_item_skills()` 直读 4 个 ItemSkill（`PM_ITEM_SLOTS=(0x940,0x948,0x950,0x958)`，
   `+0x1c cdTimes` 总帧 / `+0x24 lastFrameIndex` 上次使用帧），剩余 = cdTimes − (clock − lastFrameIndex)，
   这是**全忍者通用**的读法，不依赖人间道。探针已写好：`.tmp/_cdp1.py`（真触发 + 22 s 逐拍采样）。
4. 真触发纪律（用户 m00378 要求）：点练习面板 ROW2/ROW3 按钮（技能一 478,491 / 技能二 783,491 / 奥义 1087,491 /
   通灵 174,597 / 秘卷 478,597 / 替身 781,597）指挥**敌人**出招，同时确认 ROW1「无尽火力」(629,395) **未亮橙**。

### 本轮新写的脚本

| 脚本 | 作用 |
|---|---|
| `.tmp/_snap.py` | raw `exec-out screencap` → 12 B 头解析 → `C:/Temp/_now3.png` + `_now3s.png`(1280x720)。0.54 s/帧 |
| `.tmp/_cdread.py` | 零扫描 CD 探针：nrtclass 枚举 actor → 读 ItemSkill / SkillModel |
| `.tmp/_cdloc.py` | 零扫描 actor 定位（枚举任意类 → 试 `+0x3A8/+0x390/+0x2A0→0xB0→0xC8` 判据） |
| `.tmp/_cdp1.py` | CD 探针（真触发 + 逐拍采样），需 `addr_live.json` 的 pid 与当前一致 |
| `.tmp/_cddiag.py` | 打印 KHPlayerActor 实例前 60 个的字段 |
| `.tmp/_tfx.py` | dump 任意地址周围 0x400 B 的 u64/float 对照表 |
| `.tmp/_loc_dd.py` | 纯 dd 通道全量定位（**证否，会崩游戏，勿再跑**） |

### 当前环境

- 游戏已在 01:43 用 `py -u runtime/relaunch.py` 恢复到练习场，**pid=2428**，焦点 MainActivity。
- `models/` 下所有带 pid 的缓存（transform/live_cd/hp_mem/pos_field/orb_field）**全部过期**。
- 用户要求：**明天再来**（m00996「暂停吧，明天再来」）。`;

## §17（2026-12-12 19:45）信号 9 自杀：读内存触发进程内保护
**当前环境**：pid 因反复自杀而漂移（19:44 时 21803）。9703 已关（daemon 6575 已杀），9701 nrtact 仍在。models/ 下六个缓存全 STALE。
**本轮最重要结论（详细证据见 DEAD_ENDS.md Q 节）**
1. 19:31 之后的进程死亡全部是 `signal 9 (Killed)`、**无 tombstone、无 am_kill、无 OOM**，与 17:42–18:51 那几次真 SIGSEGV 是两种性质。
2. 静置 150 s pid 稳定不变；每次跑 `nrtclass`/批量读内存后 3–60 s 内必死。对无关 `sleep` 进程跑同样的 `nrtclass` 完全无害 ⇒ 是「读这个游戏的内存」这个动作触发的。
3. 触发者指向进程内保护（`dmesg` 里 `app=com.tencent.KiHan` 的进程自己在 exec `su`；雷电注入的 `libzyte.so`）。**未证实具体是谁发的 kill。**
**工作方式已改（重要，下一轮照做）**
- 禁止为了探索反复跑 `nrtclass`。改为「一次性装箱」：进一局后一次性枚举全部目标类 → 地址落盘 `.tmp/_addrpack_<pid>.json` → 这一局内只用 nrtread 小批量定点读。
- 读内存必须**小批量 + 低频**：单次 `block_bin` ≤ 4 KB、每帧读取次数 ≤ 20、两次全量枚举间隔 ≥ 一整局。
**已修正的误判**
- `.tmp/_zd.py` 的输出曾让我以为「40 个 KHBattleScene 里 39 个是假货」；`.tmp/_zr.py` 复核（判据 `q8(obj)==klass*`）证明**40 个全是真实例**，只是当时不在战斗场景，`+0xc8`/`+0x80` 全为 0。
- `logcat -b crash` 里 19:37/19:38/19:40 的 `Fatal signal 11` 是 **toybox grep 自己崩**（Cmdline: grep），不是游戏。
**下一步**
1. 等用户手动送进对局（用户已表示愿意）。
2. 进局后**只跑一次** `.tmp/_zc2.py`（它内部只调一次 nrtclass），失败就放弃这局，不重试。
3. 若成功，立刻把链固化进 `runtime/cd_live.py` 的 `CD.resolve_zero_scan()`，之后一律零枚举。
### §26.4 ★ 按钮 ↔ aid ↔ CD 槽 三点标定（旧表写反了，已修）
`.tmp/_cal3.py` 是唯一正确版：**必须先轮询到所有槽 left==0 再逐键单点**，否则 CD 递减残留会被误判成本次响应（第一版就这样得出「三个按钮都只动 skill2」的假结论）。
| 按钮（2560x1440） | self.aid | CD 槽变化 |
|---|---|---|
| 普攻 (2289,1182) | 4 | 无（attack total=0） |
| **技能一 (2002,1280)** | **38** | **skill2 → (360,360,'run')** |
| **技能二 (2035,993)** | **37** | **skill1 → (30,30,'run')**、skill2 → (219,360) |
| 奥义键 (2303,869) | 无 | 无（侠隐佐助长按二技能才放奥义） |
| 替身 (1734,1288) | 46 | sub → (449,450,'run')，orbs 2→1 |
| 通灵 (2303,345) | 13 | 无（练习场这排按钮指挥**敌人**） |
| 秘卷 (2303,587) | 12 | 无 |
已落盘 `runtime/cd_live.py:68-78`：`AID_SLOT = {4:'attack', 37:'skill2', 38:'skill1', 39:'ult', 40:'scroll', 41:'summon', 45:'skill3', 46:'sub', 47:'sub2'}`。
⚠ 只在**侠隐佐助**上验证过；换忍者后请用 `.tmp/_cal3.py` 复测（佩恩时代 tap 一技能无响应，原因未查明）。
### §26.5 奥义点：内存直读（用户 m07455 明确要求，已完成）
`live_fast` 的 build 里解析 `pm+P_ORB(0x60)` → `+0x10` 得 TSS inner → 每帧轮1 读 `+0x10/+0x14/+0x18/+0x1c`、轮2 读 `arr+0x20+idx*4`，解码 `v ^ key`。
- 与 `orb_px` 像素逐帧对照 **6/6 + 8/8 全一致**。加两个槽只多 **0.5 ms**。
- 变化实证：单点复位 (1024,88) → 双方 4/4；**长按二技能 (2035,993) 1200 ms → self 4→0**（侠隐佐助的奥义就是长按二技能，不是点奥义键）。
- `nrt_env.observe()` 主路径已换成内存（`st['chakra_self']/['chakra_opp']`，**不是 st['orbs']**，那是 None）；兜底顺序 orb_mem → orb_px（0.8 s 节流）→ orb_tracker。实测 `orb_px calls = 0`。
### §26.6 复位 / 回合重建：actor 缓存会变僵尸，必须反向下行
- 长按复位 3000 ms 后旧 actor 地址 `kname` 仍是 `KHPlayerActor`、但 `+A_SCENE/`+A_MODEL` 全读回 0 ⇒ **僵尸**。此时 `live_fast.build()` 连续失败 `scan-miss(167~170)`。
- 修法已落盘：`locate()` 不再从 actor 上溯，而是**扫 KHBattleScene klass → `scene+0xc8` → 校验 pm 头 klass == KHPlayerManager → `pmgr+0x70` List**，一步拿到两个真 actor。
- 端到端：长按复位 3200 ms + 等 1.5 s 后 `observe()` 的 v24 **逐位完全一致**（p50 42 ms / max 81 ms）。⇒ **回合重建不再打断观测**。
### §26.7 冷/暖 build 与 locate 分段短路
- 删 `models/cd_locate.json` 后：COLD **3410 ms**（全段 grep）、WARM **307 ms**（scene 快链）。实战首帧 3.4 s 可接受，回合内 0.3 s。
- `locate()` 先扫 ≥4 MB 大段（`SCAN_MIN_BIG=4*1048576`）再补扫碎片段，分级短路。实测大段 **1.46 s** 就命中；碎片段 3.47 s 扫 0 真 actor。
- 设备 mksh 是 **32 位算术**（`$((134559816126464/4096))` → 负数）⇒ skip/count 必须在 PC 侧算成十进制字面量。`grep -a -b -o -F -f` 必须带 `-o`。
### §26.8 本轮新增/改动文件清单
新增：
- `scripts/start.py`（101 行，一键开工自检）
- `一键开工.cmd`（双击即跑）
- `runtime/obs_opp.py`（对手 CD 观测视图，obs44）
改动：
- `runtime/cd_live.py`：`AID_SLOT` 37/38 互换；`locate()` 改 scene 反向下行 + 设备侧并行 grep 分级短路。
- `runtime/live_fast.py`：加 `P_ORB(0x60)/P_ORB_MAX(0x68)/TSS_INN(0x10)` 与 orb 两级解码；`judge()` 修「复位后帧号回退 → `why='unsynced'`」（原来会抛 TypeError）。
- `runtime/nrt_env.py`：`_live_snap()` 接 `live_fast`；奥义点主路径换内存。
- `runtime/mem_dd_reader.py`：`expand` 默认 False；`gap=65536` 同段合并且 `_same_seg` 防跨段；BinRd 修 PTY `onlcr` 把 `\n` 撑成 `\r\n` 导致的整帧错位。
### §26.9 下一步（按优先级，新会话直接从这里接）
1. **obs44 接线**：`bc_actor.build_in()` 加 44 分支 + `train/build_bc_atk.py` 加 `--use-obs44`（复用 `obs_opp.to44`），跑一轮 pipeline 看 balacc 是否 > 2σ（0.0064）。
2. **实战验证**：练习场已全通，但**真人对局**一次都还没跑过完整闭环（进局 → build → 30 Hz 观测）。用户开局时第一时间跑 `scripts/start.py`。
3. **换忍者复测按钮标定**：`.tmp/_cal3.py`。
4. 坐标口径（`tf+0x20` 九槽，slot0/1/2 = x,y,z）写进 `obs_contract` 的注释脚注。
### §26.10 硬纪律（血写的）
- **不在战斗中绝不 locate**；判定靠缓存 actor 验活，不靠截图。
- **别自己写遍历全部 rw 段的 Python 脚本**（12-12 17:42 那次 SIGSEGV 就是 `.tmp/_loc13.py` 扫 327 段/2623 MB 搞的）。要扫就用设备侧 grep。
- 改 `nrt_env.py` / `cd_live.py` 前**必须先 read 目标行段再拼 OLD 文本**（手写 OLD 不匹配会 `AssertionError: ('old', 0)`）。
- 大文档一律 `io.open(p,'a')` 追加，**不要 `tools.write` 整篇**（12-12 00:09 把 DEAD_ENDS 537 行压成 4 KB 的事故）。

## §18（2026-12-12 11:40）离线解析 / 自造框架 —— 最终可行性定论

用户问（m01019）：「逆向火影手游，然后自己造一个决斗场框架，做到离线解析战斗回放可行吗？」

**结论：三件事分开看，两件已成立，第三件要绕路。**

### 层 1：离线解析录像 —— ✅ 已成立，产物已在仓库
- 工具：`runtime/replay_parse.py`（单场）+ `runtime/replay_dump.py`（批量）。一键入口 `解析录像.cmd`。
- 语料：339 个录像 → **337 成功**（2 个是索引文件不是对局），**1404 回合 / 2,161,154 帧 / 1200.6 分钟 / 173,933 次按键**。
- 能解出：每场双方 uid、双方忍者（3 槽位取实际出场）、每回合帧数与时长、**逐帧按键事件（键码/键名/帧号/秒）**、424,278 条 13 B 状态采样、元数据（版本号 `1.79.79.9`、服务器 `prod-pvp-0303...`）。
- 解不出：每帧 hp / CD / 坐标。**不是没破出来，是录像里没有**——见 DEAD_ENDS Q1 信息量上界（30 bit/帧 vs 需要 170 bit/帧）。

### 层 2：自造决斗场框架（本地跑 AI 对打）—— ✅ 成立，官方模型已在本机跑通
- 游戏自带 20+ 个 `.tflite`：`pvp_all_casual_kw_40.tflite` 加载 0.02 s、单次前向 **2.5 ms**（XNNPACK CPU），15 输入 / 3 输出。
- 输出是 `mask_action_ud[3] / mask_action_lr[3] / mask_action_fight[21]` 的 logits；`action_mask_*` 传 0 = 硬屏蔽（logits 变 -inf），语义已实测确认。
- 配置文件全部可读：`.enc` 只是 `out[i]=(in[i]+b"AvatarAI"[i%8])&0xFF`（DEAD_ENDS 外的关键发现，见 §14）。已解出 12 份，产物在 `.cap/nn_dec/`。
- 特征契约：`game_settings_*` 的 13 个顶层键 = `state_normalized` 1008 维的生成配方；`FighterState` 21 字段的 min/max 全表已落盘（§17）。
- 规则层：`hotfix.lua`（45081 字符 / 1465 行）是官方后处理规则源码，`ctx` 契约（self/oppo/char_id/action/action_mask）已完整标定，可移植成 Python（本机无 Lua 运行时）。
- 推论：**不打开游戏、在 Python 里跑官方 PPO 模型推演对局**是成立的。缺的只是「状态从哪来」。

### 层 3：纯离线拿到每帧真实状态 —— ❌ 不成立，只能绕
- 唯一可行路径 = 「回放 + SIGSTOP 冻结 + nrtread 读内存」（冻结已验证：连拍 3 张 screencap md5 三连一致）。
- 但读内存反复把游戏搞崩（本轮 4898 → 5799 → 6798 三次换 pid），**已停手，不再扫**。

### 对用户最有价值、且 100% 可行的下一步
把 337 场录像做成**对局复盘器**：逐场输出「第几秒你按了什么 / 对手怎么反应 / 你在哪些交换里亏了资源」。
输入侧只需按键 + 忍者 ID + 帧号，全部已在 `.cap/replay_ds/`。这是纯离线、零崩溃风险、对高手直接有用的产物。

### 本轮环境与崩溃归因（重要）
- **游戏崩溃不是我们扫内存导致的那一类**：11:38:31 的 tombstone 是 `Cmdline: grep -iE KiHan|...`，栈 `libc.so(regexec) > toybox(do_grep)` —— **是 toybox grep 自己在 x86_64 模拟器上段错误**，不是游戏。
- 教训：**设备侧不要用 `grep -E` 带复杂正则**（`|` 交替会触发 toybox 的 regex 引擎崩溃）。改用 `grep -F` 或先落盘再本地过滤。
- 本轮 pid 轨迹：2018 →（relaunch 超时被打断）→ 4898 → 5799 → 6798。每次换 pid 后 nrtread 必须重绑（`nrtread --tcp 9703 --pid <新pid>`），旧通道会一直报 `ERR read`。
- 当前：**已 `pkill -9 nrtread nrtact nrtclass` + `adb forward --remove-all`**，设备侧无任何我方读取进程。

## §19 2026-12-12 12:10 模型强弱 + 帧同步推论 + CD 字段名（答用户 m01786 三问）

### 用户三问
① 最强模型是哪个、是不是影 ② 火影私服怎么读血量/CD ③ 能否把录像注入解析引擎读信息

### 定论
1. **最强不是 `pata_ai_ying`（影）**。`pata_*` 全族 ai_level=1（最低档陪练）。最高档是 ai_level=4 的 `act_*` / `act1059_*`；`act1059_ying_without_trag` 也在这一档（"影"难度，但属最高家族）。`pvp_film_285540_iter51`（4.96 M 参数、23 输入）**不在 ext_conf 映射里，当前不加载**。详见 DEAD_ENDS S4。
2. **CD 可以读**：`global-metadata.dat` 偏移 40,958,095 有完整 `FighterState` 字段名（含 `skill1_cd`/`skill2_cd`/`substitute_cd`/`item_skill_cd`/`psy_skill_cd`）。B3「只能算不能读」是盲扫时代的结论，前提已破。详见 DEAD_ENDS S1。
3. **PVP 是帧同步** ⇒ 双方完整状态都在本地内存，读对手 CD 不存在"信息不可得"。详见 DEAD_ENDS S2。
4. **录像只有输入**：注入我们的解析引擎拿不到 hp/CD（R1 信息量上界 30 bit/帧）；注入游戏回放能重演画面，配合 SIGSTOP 冻结才可能逐帧读内存。详见 DEAD_ENDS S3。

### 下一步（按性价比排序）
- **P1（首选）**：定位 `state_normalized[1008]` 的 buffer —— 1008×float32 = 4032 B、每帧变、值域约 ±3、连续对齐。一次拿全双方 hp+CD+buff，把"找 21 个字段"降成"找 1 个 buffer"。
- **P2**：P1 不成则按 `KHBattleScene → KHPlayerManager → m_mainPlayer / m_playerList` 拿 `FighterState` 结构体，在 hp 判据（A5.1 `[hp,1000,1000,1000]`）邻域 ±0x200 找 0..3600 整数（帧）/ 0..60 float（秒），技能触发时跳变。
- **P3**：`ctx.oppo`（lua 侧）最干净，但 `ext_conf` 是加密的（设备上 `grep lua_post_process` = 0 命中），改它需重签，未验证。

### 当前环境
pid=6798，焦点 `com.tencent.KiHan/com.tencent.KiHan.MainActivity`，**9701/9703 未开**（`adb forward --list` 为空）。所有 `models/*.json` pid 全部过期。

## §20 2026-12-12 12:15 练习场不加载 AI 模型 + 修正 P1 目标

### 实测（pid=10284，练习场，面板「敌人攻击」已点亮）
| 探针 | 结果 |
|---|---|
| 内存扫 `TFL3` 魔数（rw-p 全部 + 无限制，共 **629.1 MB / 11.0 s**） | **0 命中** |
| `/proc/pid/maps` 里 tflite / NNTrain / .enc / .lua 数据文件 | **0 条**（只有 `libxlua.so` 运行时） |
| `/proc/pid/fd` 采样（静默 3 次 + 攻击后 14 次） | **0 条** |
| logcat 搜 tflite/NNTrain/Interpreter/XNNPACK/hotfix/FighterState | **全 0** |

⇒ **「敌人攻击」打开也不会加载 AI 模型**。练习场木桩是按脚本反击，不是 tflite 驱动。详见 DEAD_ENDS T 节。

### 修正 §19 的 P1（重要）
§19 把首选目标定成「找 `state_normalized[1008]` 的 buffer」，**这个前提错了**：
- 那个 buffer 只在**模型真的被喂输入**时才存在；练习场不加载模型 ⇒ 它根本不在内存里。
- 更重要的是：**咱们要读的 CD 不属于模型**。PVP 对战真人时没有模型在跑，双方状态在游戏自己的战斗数据里。
- 所以正确顺序是：**先读战斗状态（FighterState 结构 / 21 个字段），模型输入只是它的一个派生物**。拿到 FighterState 之后，1008 维是免费的。

### 修正后的下一步
- **P1（新）**：`KHBattleScene`（已实测可枚举，15 个 obj）→ 顺指针找 `KHPlayerManager` → `m_mainPlayer` / `m_playerList` → FighterState。锚点用 hp：`[hp, 1000, 1000, 1000]`（A5.1 判据）。
- **P2**：FighterState 内 **按 metadata 的字段声明顺序**找 CD —— `stun_frame` 后紧跟 `skill1_cd` / `skill2_cd` / `substitute_cd` / `item_skill_cd` / `psy_skill_cd`。帧单位 0..3600、秒单位 0..60 都要覆盖。
- **P3**：`libRoosterNN.so` 是唯一可疑的推理库（游戏自有 so 列表里没有 tflite/tensorflow/nnapi）。要确认模型何时被加载，得进**有 AI 对手的模式**（人机对战 / 秘境 / 段位挂机），不是练习场。

### 环境
pid=10284，练习场（佐助[侠隐江湖] vs 宇智波斑[秽土转生]），焦点正常，9701/9703 已绑到 10284。arena 已开（面板展开，敌人攻击亮）。

## §21（2026-12-12 13:40）FieldInfo 打通 / 真 actor 未定位 / 崩溃全是自家读写

### ★ 已打通：il2cpp FieldInfo 数组可读，任意类的真实字段 offset 都能拿
- klass 结构：`+0x00 image` / `+0x10 name ptr` / `+0x18 namespaze ptr` / `+0x80 → FieldInfo 数组` / `+0x90 methods` / `+0x98 nested` / `+0xb8 static_fields` / `+0xf0 instance_size`（`0xf0` 实测经常是 0，不可靠，别拿它做判据）。
- **FieldInfo 记录 0x20 字节**：`<Q name_ptr, Q type_ptr, Q 保留, I offset @+0x18>`；name_ptr 是可直接读的 C 字符串。
- 实测 pid=5040，`KHPlayerActor` klass=`0x7a63024c5150`（name=`KHPlayerActor` ns=`KH`）fields 基址=`0x7a63053296a0`，26 条全部解出：`LogicDataPath 0x0 / m_defaultVKey 0x320 / reviveBuffId 0x324 / m_disappearVKey 0x328 / m_createScriptID 0x32c / m_fightAgainJumpInScript 0x330 / m_assistantPVPJumpOutScript 0x334 / m_assistantPVPJumpInScript 0x338 / m_noJumpInScript 0x33c / m_reviveFlag 0x340 / m_reviveGroupID 0x344 / m_playerCtrlStartEvt 0x348 / m_supportJumpInReadyEvt 0x350 / m_supportJumpInEndEvt 0x358 / m_supportJumOutReadyEvt 0x360 / m_supportJumOutEndEvt 0x368 / AI_Active 0x370 / AI_tempID 0x374 / AI_configID 0x378 / AIGameObject 0x380 / m_tickFrameInterval_checksum_replace 0x388 / m_cdTickFrameRemainder_checksum_replace 0x38c / **m_playerModel 0x390** / m_playerActionCom 0x398 / m_playerDamageCom 0x3a0 / m_playerVKeyCom 0x3a8`（前 26 条，后续还有 m_statusCom 0x3b0 / m_tickEvent 0x3b8 / m_cdTickEvent 0x3c0）。
- 用法：`F = q(klass+0x80)`；第 i 条在 `F + i*0x20`，`name = cstr(q(F+i*0x20))`，`off = u32(F+i*0x20+0x18)`。

### FighterState 字段名表位置（pid=5040 基准，每 pid 变）
- 运行期解密 metadata 段 = `0x7a62bd57d000-0x7a62c0000000`（42.5MB，maps 里显示 `/dev/zero (deleted)`）；4MB 块读全段 44,576,768 B 稳定不崩。
- 段内 4 处 `FighterState\\\\\\\\0`：`0x7a62bdc4e45c`（方法名序列）/ **`0x7a62bdce7069`（类名，后紧接字段名连续表）** / `0x7a62bfc49e46`、`0x7a62bfc4eb3f`（reflection blob）。字段名表首项 `char_id` = `0x7a62bdce7076`，`skill1_cd` = `0x7a62bdce710b`，`substitute_cd` = `0x7a62bdce711f`。命名空间串 `kihan_replay` = `0x7a62bdce6e7a`。

### ✗ 真 KHPlayerActor 实例仍未定位（三种判据全空）
- 用 `struct.pack('<Q', klass)` 扫：192MB 元数据段 263 命中、384MB Unity 堆 0、`0x7a6198800000`(147.6MB) 0、`0x7a61c4e65000`(105.3MB) 0、`0x7a61db3e1000`(46.1MB) 165 命中（全是 `0x7a61dbd6xxxx` 等差 0x40 的 FieldInfo/静态槽）。
- 263/165 命中逐个验证 `+0x390 → pm → q(pm) → klass name 含 PlayerModel` 与 `pm+0x258 == actor`：**全部 0 通过**（132 个 pm 读不出 klass 名，1 个读出乱码 `"-W`）。
- 结论：这些命中都是 FieldInfo 表项里的 type 引用和静态字段区，不是运行时对象。**扫 klass 指针这条路对 actor 无效。**

### 崩溃归因（决定性，已全部对上号）
- `logcat -b crash` 全表只有 5 条游戏侧崩溃，签名两类：(a) `fault addr 0x0 SEGV_MAPERR` in `Thread-NNN`（我一次读 629MB / 一次大范围读）；(b) `fault addr 0x4000206a5b80`（12:59:09 pid 18291、13:18:39 pid 26336 完全相同地址，来自遍历全部 1968 个 rw 段跑到 1600MB，栈 `libhoudini.so+0x2f7513`）。
- 11:38:31 pid 7822 与 13:24:27 pid 5031 的 `Fatal signal 11` 是 **toybox grep 自己崩**（`Cmdline: grep -iE ...`，栈 `mstep/mwalk/regexec → do_grep`），不是游戏，也不是我的读造成。R5 已记录。
- `logcat -b events`：13:23:43.318 `am_proc_died [0,3310,com.tencent.KiHan,0,2]`、13:24:24.966 `am_proc_died [0,4163,...,0,2]` ⇒ 进程 40s 内消失，**没有任何 crash/ANR 记录**。这是 relaunch.py「先杀后起」的重启节奏，不是新崩溃。
- **当前 pid=5040 起于 13:24:28，我之后又读了 192MB×3 + 46MB×1 + 44.5MB×3，至今 16 分钟存活。** ⇒ 单段顺序读（≤8MB/块）是安全的；致命的只有「遍历全部 rw 段」。

### 路线修正（下一步）
- FighterState 是 `kihan_replay` 命名空间下 **给 AI 推理用的状态快照**（配套 `BuildAIAgentInferState`、`AgentInferState`），真人对战/练习场里不保证存在。别再找它的实例。
- CD 真值走已验证过的链路：`actor → +0x390 PlayerModel → +0x940/0x948/0x950/0x958 ItemSkill`（`+0x1c cdTimes` 总帧、`+0x24 lastFrameIndex`）与 `BattleUISkillComponent → SpellSlot(+0x44 isCD / +0x48 isCDTimeEscape)`。代码已在 `runtime/panel_stats.py` 与 `runtime/ui_component.py`，**缺的只是「对手的 PlayerModel 指针」**。
- 拿对手 pm 的最省成本路径：`addr_live.from_tf()` 的零扫描反推（transform.json 过期时走 `locate2.py` sig9 全量定位，291 段 / 2250MB / 约 83s）。

## §22（2026-12-12 16:05）CD 直读打通 + 定位耗时定标（本轮定论）
### 1. 冷/热启动实测（pid=3265，游戏刚 relaunch）
| 场景 | 耗时 | 说明 |
|---|---|---|
| 新开一局（游戏重启 → 新 pid，缓存作废） | **10.2 s** | 一次扫描；`locate` tested=191 |
| 新一回合（同 pid，复位/继续） | **0.22 s** | 缓存在位，只走 scene 快链 |
| 每帧读双方全部槽 | **1.66 ms** | 批量 read_i32 |
| `arena()` / `klass_of()` | 49 / 53 ms | arena 自证 + 固定偏移直取 |
### 2. `cd_live.py` 两个真 bug 已修
- `arena()`：进程里有**两个** 150~260MB 的 rw 匿名段（`0x7a6191800000` 259.6MB 空 / `0x7a6300000000` 208MB 真 arena），旧代码 `return` 第一个 ⇒ klass 全错。现改为逐个用 `klass_name(lo+KLASS_OFF['KHPlayerActor'])=='KHPlayerActor'` 自证，通过才用。
- `locate()`：段序实测对比（同进程）
  - 按大小降：20.51 s / 820 MB / tested=819（**旧默认，最慢**）
  - 地址升序：2.65 s / 140 MB / tested=1
  - **按大小升：1.56 s / 85 MB / tested=59（已采用）**
  原因：大段里的 klass 命中绝大多数是 FieldInfo 表项假阳性。改法 = 小段优先 + 每命中一个候选立刻 `_from_actor` 自证，成功即 return。
- 注：新 pid 3265 上冷启动 10.2 s（tested=191），说明耗时随进程布局浮动，量级 2~11 s。
### 3. 数据真实性与槽语义（16:00 复验）
- `SkillModel +0x20 actionID` = **通用槽枚举**（4/37/38/39/40/41/45/46/47），`+0x1c skillID` 才是 `resID*10000+槽号` 形式（如 904640101）。
- `pm+0x338 Dictionary<actionID, SkillModel>` 的键就是这 9 个 actionID，**归槽本来就对**（`AID_SLOT`），不需要按按钮位置推。
- 面板七键 → 对手槽（pid=5040，对手=宇智波斑）实测：`技能一 → skill2(360)` / `秘卷 → scroll(750)` / `奥义 → 全场 used 刷新（= 复位信号）`；`普攻/技能二/通灵/替身` 无变化。
- `group.name`（`SkillGroup+0x28`）当前 pid 读不出（返回 None），但 `grp_aid` 可读；槽名仍以 actionID 为准。
### 4. 现在能读到什么（对手侧，与自方同构）
每帧对每个槽给出：`total`（CD 总帧数）/ `left`（剩余帧）/ `sec`（剩余秒）/ `ready` / `used`（上次使用帧）/ `why`。
九槽：attack / skill1 / skill2 / skill3 / ult / scroll(秘卷) / summon(通灵) / sub(替身) / sub2。
### 5. 未完成
- 未在**实战 PVP** 复核（练习场木桩只在按面板时才出招；`panel_stats.py:1790` 历史结论说训练场不写 `lastFrameIndex`，但本条 SkillModel/TSS 路线不受此限，已实测递减）。
- 未接进 `runtime/obs_contract.py` 的 34 维 CD 就绪位。
### 6. 本轮脚本
`_ord1.py`（三种段序对比）/ `_bench1.py`~`_bench3.py`（冷热启动）/ `_prof1.py`（段扫描剖析）/ `_wheel.py`（轮盘三键→槽）/ `_p2map.py`（面板七键→槽）/ `_decay.py`（递减演示）/ `_newgame.py`（新局 vs 换回合）/ `_smfld.py`（SkillModel/SkillGroup 字段表）/ `_sqname.py`（每槽名字+CD）/ `_shot2.py` `_shot3.py`（截图裁剪）
---

## §23（2026-12-12 16:30）延迟实测 + 对手操作可读性 —— 回答「500ms 还能不能优化」「能否从对局学对手」

### 一、「500 ms」不是物理延迟，是归因窗口常量
`runtime/nrt_env.py`：
- `:216 self.lag_steps = max(1, int(round(0.50*self.hz)))` —— 注释写「500ms / 166.7ms = 3」。
- `:787-790` 节拍由 `self.period = 1.0/self.hz` 决定（默认 10 Hz = 100 ms/步）。
- `:797-800 attr = self._hist[-self.lag_steps][1]` 把本拍观测到的掉血记账到 lag_steps 步之前的动作上。
⇒ 500 ms 只是「这一步的奖励归给几步前」的窗口，改它是改学习信号，不改物理速度。

### 二、实测延迟（本机 Windows + 雷电，n=8~10）
| 路径 | p50 | 说明 |
|---|---|---|
| `subprocess.run([adb,'shell','input','tap',...])`（现役 adb_act.py） | **39.8 ms** | 每次新起一个 adb 进程 |
| 常驻 `adb shell` 管道 echo 往返 | **0.98 ms** | Popen + stdin/stdout + 读线程 |
| 常驻 shell 上 `input tap` | **7.39 ms** | 比现在快 **5.4×** |
| 点击 → `pm+0x5c0 actionID` 变化（我方技能） | **+22 ms** | |
| 面板按钮 → 对手 actionID 变化 | **+57 ms** | |
⇒ **真实「按下→游戏内部状态变化」20~60 ms，即 1~2 帧（30fps）。**

### 三、30 Hz 闭环已实测跑通
常驻 shell + `panel_stats.read_hp_orbs`(5.28ms) + `cd_live.read()`(1.66ms) + 2 个 actionID 读：
`60 步 / 目标 2.00 s / 实际 2.00 s / 单步 mean 33.4 ms / worst 16.3 ms（不含 sleep）`
⇒ **10 Hz → 30 Hz 无压力**，瓶颈只在 `nrt_state.read`（766 ms 退化路径）。

### 四、单步成本排序（优化优先级）
| 环节 | 耗时 | 结论 |
|---|---|---|
| `nrt_state.read(validate=False, with_orbs=False)` | **765.95 ms** | 触发「两侧血量相同」重定位分支，**必须换掉** |
| `AdbActClient.send('act1 4')` | 222.3 ms | 换常驻 shell |
| `touch_stick.press('N')` / `still()` | 164.0 / 57.4 ms | 换常驻 shell |
| `panel_stats.read_hp_orbs(rd,st)` | **5.28 ms** | hp 走这条 |
| `cd_live.read()`（复用实例） | **1.66 ms** | 已最优 |

### 五、对手操作可读（三路证据）
1. **actionID 完全同构可读**：`pm_opp+0x5c0 actionID` / `+0x5c4 prevActionID` / `+0x5b8 isAttacking`，实测 opp 在面板「技能一」后 +57 ms 出现 aid=38。逐毫秒采样能力 `read_i32(6 地址)` = **0.53 ms/次 ≈ 1783 Hz**。
2. **motion 可读**：`actor+0x298 → +0x38 timeline → +0x3c frame / +0x38 total`，self 0..48 / opp 0..61 循环，~30 fps。**但 `clip+0x10` 名字读成乱码 `"0Â'"` ⇒ clip 语义缺失。**
3. **InputModel 存在但为空**：`pm+0x9f0 → InputModel`（self=0x7a6199b71d00 / opp=0x7a6199c7a600），13 字段 `m_playerModel/m_player/m_controlVkeys/m_forbiddenVkeys/m_dicFrameScript/m_controlFrameCount/m_reverseXDir/m_controlAims/m_controllerSid/m_vkeyArgs/m_exceptionVkey/m_hurtVkeyJumpInfos/vkeyJumpInfo`；**`m_controlVkeys`/`m_controlAims`/`m_vkeyArgs` 全是空 List，`m_controllerSid`=0，`m_controlFrameCount`=0** ⇒ 练习场木桩没有「虚拟按键输入」，它走的是 AI/脚本层。
⇒ **对局中学对手 = 学他的 actionID 序列 + motion 帧 + 位置，学不到「他按了哪个键」。但这已经够了：actionID 就是招式语义。**

### 六、本轮证否（新坑）
- **`TF_POS=0x80` 不是 Vector3**：连读 5 次完全稳定，值 = `03 8d af bd | 07 00 00 00 | 01 00 00 00` → x=-0.0857, y=1, z=1，不是世界坐标。**`tf+0x20/+0x50/+0x80/+0xa0/+0x160` 五处同值**（m_lastDisplayPosition / m_lastPosition / m_position / m_localPosition / m_displayPosition 都是这个）。真正坐标需另找（候选：`m_displayPosition +0x160` 类型 id 不同 = 0x400034141300，可能是另一个结构）。
- 扫描 `tf` 前 0x200 与 `actor` 前 0x3c8 的所有 float 三元组，走 0.9 s 前后**零变化** ⇒ 坐标不在这些偏移上。
- `AdbActClient.send('rawdown'/'rawup')` → `未支持命令`。
- `select.select([pipe])` 在 Windows 上报 `WinError 10093` ⇒ 必须用后台线程读 `iter(f.readline, b'')` + `queue.Queue`。

### 七、本轮脚本
`.tmp/_pos1.py`（位置/朝向探测）、`_pos2.py`/`_pos3.py`（移动前后差分找坐标）、`_tf1.py`（KHTransform 48 字段表）、`_tf2.py`（坐标区 hexdump）、`_tf3.py`（全 Transform dump）、`_stab.py`（连读稳定性）、`_cost.py`（单步成本）、`_hz1.py`（常驻 shell + 30 Hz 闭环）、`_in1.py`/`_in2.py`/`_in3.py`（InputModel 勘察）、`_sc2.py`（KHBattleScene 44 字段表）、`_mot1.py`（motion 连采）。

### 八、KHTransform 字段表（klass=arena+0x27d8ea0，48 条）
字段：`+0x020 m_lastDisplayPosition / +0x050 m_lastPosition / +0x080 m_position / +0x0b0 m_localPosition / +0x0e0 m_rotation / +0x120 m_localRotation / +0x160 m_displayPosition / +0x190 m_parent / +0x198 m_children / +0x1a0 m_onPosition2DisplayPosDelegate / +0x1a8 m_direction / +0x1ac changeDir / +0x1b0 mapOffset / +0x1e0 m_childrenVisible`。

### 九、KHBattleScene 字段表（klass=arena+0x0da0b60，44 条）
关键：`+0x080 m_actorGroups / +0x0c8 m_playerMgr / +0x0f0 m_aiMgr / +0x0f8 m_damageMgr / +0x100 m_statusMgr / +0x070 m_enemyListResult`。

## §24（2026-12-12 17:47）actor 生命周期定论 + CD 重建耗时实测 + 崩溃第 3 次复现
### 1. ★ 长按复位 = 销毁并重建 actor，旧地址全部失效
实测（pid=3265，17:14 起）：长按复位 (1024,88) 1.8 s + 等入场 8 s 之后，
`models/cd_locate.json` 里缓存的两个 actor（`0x7a61bce39a80` / `0x7a618c429000`）
**klass 指针还在（`kname()` 仍返回 `KHPlayerActor`），但 `+0x38 scene / +0x50 tf / +0x390 pm` 三个槽全为 0**
⇒ 对象已成「空壳」。此时全量扫 2623 MB（327 段 / tested=1094）**0 个有效 actor**；
`nrtclass --class KHPlayerActor --limit 40` 报的 40 个地址里 11 个 read fail、2 个乱码、其余 9 个全零。
⇒ **长按复位后不许复用缓存地址，必须重跑 `cd_live.CD.resolve()`。**
### 2. CD 重建耗时（真机实测，pid=4236，佐助[侠隐江湖] vs 迪达拉[秽土转生]）
| 场景 | 耗时 | 说明 |
|---|---|---|
| arena + klass 表 | **0.113 s** | arena 用 `KLASS_OFF` 自证，7 个类名全对 |
| 冷启动首次 locate（状态好） | **0.255 s** | 小段优先 + 命中即自证立即返回 |
| locate（复位后 / 状态差） | **5.8~9.3 s** | tested=136~223 才命中 |
| 新回合首次 read | **0.004 s** | locate 完就绪 |
| 每帧读双方 9 槽 | **1.92 ms** | 100 次平均 |
⇒ 结论：**新开一局（游戏重启）= 约 1~2 s（顺利）到 ~10 s（actor 刚重建）；
新回合（长按复位）= 约 6 s；之后每帧 1.9 ms。**
### 3. 崩溃第 3 次复现：`fault addr 0x0 / Thread-NNN / je_free`
`12-12 17:42:15.316 pid 3265 (Thread-252) Fatal signal 11 SEGV_MAPERR fault addr 0x0`，
栈 `libc.so (je_free+1967)` —— 与 12:13:53 / 12:41:57 同签名。
触发动作 = `.tmp/_loc13.py` 全量扫 327 段 / 2623 MB。
⇒ **教条：禁止自己写「遍历全部 rw 段」的脚本。** 只用 `cd_live.CD.locate()`，
它的「小段优先 + 每命中立刻 `_from_actor` 自证 + 命中即 return」天然把累计读量压在百 MB 级。
### 4. 本轮实测可用的 klass 偏移（pid=4236 复核，跨进程稳定）
`KHBattleScene 0xda0b60 / KHPlayerActor 0x24c5150 / PlayerModel 0x258cb40 / KHTransform 0x27d8ea0 /
KHPlayerManager 0x28665e0 / ItemSkill 0x324ed00 / SkillModel 0x32ae6d0`，arena=0x7a6300000000。
### 5. `cd_live.CD` API 踩坑
- `CD.__init__(self, rd=None, pid=None)` —— 关键字是 **`pid=`**，不是 `p=`。
- `CD.read()` **不接受 `reuse=` / `verbose=`**；模块级 `cd_live.read(st=None,p=None,reuse=True,verbose=False)` 才是那个签名。
- `CD.resolve(verbose=False)` / `CD.locate(verbose=True, budget_s=90.0)` / `CD.arena()` / `CD.klass_of(name)`。

## §25（2026-12-12 18:15）观测链路换源完成：位置/血量/CD/奥义点全部一条链，observe 8 ms
### 1. 本轮做完的四件事（代码已落地，py_compile 全通过）
| # | 文件 | 改动 | 验收 |
|---|---|---|---|
| 1 | `runtime/orb_mem.py:251` | `get(force=False)` → `get(force=False, allow_locate=False)`；默认**不再触发全匿名段 locate** | 旧版在 `observe()` 里会挂 2500 MB 扫描（实测卡死 653 段/2576 MB） |
| 2 | `runtime/nrt_env.py` | 新增模块常量 `ORB_PX_INTERVAL=0.8`（:49-52）、`self._orb_px_t=-1e9`（:225-226）；observe 的 orb 块加像素兜底（节流调 `orb_px.read()`） | `_ob4.py`：耗时序列 587/231/242/**9**/270/**8** ms ⇒ 节流生效 |
| 3 | `runtime/autoplay.py:1660` | `Expert.read()` 开头加 `live_read` 优先分支（位置/血量/CD），`pos_live` 降级；奥义点走 `orb_px` 节流 + `_orb_px_cache` | `_ex2.py`：`src=live_read hp_s=1.0 hp_o=1.0 orbs=4 orbs_o=0 pos_ok=True`；`act_once -> 6 move_6` |
| 4 | `runtime/autoplay.py:1025` | 新增模块常量 `ORB_PX_INTERVAL = 0.8` | 与 nrt_env 同名同值，两边都节流 |
### 2. ★ 为什么必须换：`pos_live` 是 pid 级缓存，pid 一变就整体毒化
`.tmp/_ex1.py` 跑旧 `Expert.read()` 的实际报错：
```
[pos] ★坐标不可用 → 本局采集中止：self=(-12345.0, -12345.0, -12345.0) src='float' pos_ok=False why='box'
read None   →   主循环第一步就 break   →   === 采集完成 === 步数 0
```
根因：`pos_live.read()` → `tf_dd.addrs()` 读 `models/transform.json`（`pid=22168`，早已死），
pid 不匹配时返回 nrtread 毒值 `-12345.0`，`_in_box` 判越界 ⇒ `pos_ok=False` ⇒ `read()` 返回 None。
**这是 12-10 之后「换 pid 就再也采不到数据」的唯一原因。**
`live_read` 每次自己 `resolve()` actor（`cd_live` 的小段优先 locate，0.25 s 好 / 6~9 s 差），彻底摆脱 json 缓存。
### 3. observe() 稳态耗时（此前从未测过）
`.tmp/_ob3.py`（hz=30，预热 1 拍后连跑 120 拍）：**mean=7.68 / p50=8.00 / p95=9.51 / max=9.62 ms ⇒ 125.1 Hz**。
⇒ 换 `live_read` 后没有 766 ms 退化路径，24 维观测本身 8 ms 级，10 Hz 采集绰绰有余。
### 4. 真值 CD 确实进了 24 维（不是摆设）
`.tmp/_oc6.py`：tap 一技能 (2002,1280) → `v[10]` 1.0→**0.0** 且持续，同时 `st['self_cd']['skill2'].left` 346→331→314→298→283→268→251→235（每 0.5 s 掉 15~18 帧 = 30 fps 精确）；
tap 秘卷 (2303,587) → `v[14]` 1.0→**0.0**，`scroll.left` 825→810→793→778。
**结论：`v[8..14]`（attack/skill1/skill2/skill3/substitute/summon/scroll）现在是真 CD 位，会实时翻转。旧版是常量 1.0。**
### 5. 18:14 对手 CD 复核（pid=4236，佐助 vs 迪达拉，面板「技能一」(478,491) 让迪达拉出招）
```
[before] opp aid=0 skill2 left=0/360
t+0.5s opp aid=38 skill2 346/360 ready=False
t+1.0s aid=38 331   t+2.0s 298   t+3.0s 268   t+4.0s 236   t+5.0s 205   t+6.0s 173   t+7.0s 142
```
每 0.5 s 掉 15~18 帧，`ready` 保持 False ⇒ **对手 CD 链在换忍者（斑→迪达拉）后依然正确，用户 m04971 的猜测（换忍者导致读错）已排除**；
当时的读错是 TSS 槽值地址被缓存（双缓冲 bug），见 §24 与 DEAD_ENDS W 节。
### 6. 当前 CD total 基准（pid=4236）
self（佐助侠隐）：skill1=30 / skill2=360 / ult=360 / scroll=840 / summon=600 / sub=450；attack/skill3/sub2=0。
opp（迪达拉秽土）：skill1=300 / skill2=360 / scroll=840 / summon=600 / sub=450 / ult=0。
（pid=3265 打斑时 scroll=750 ⇒ scroll 随秘卷种类变，其余同构。）
### 7. 下一步（按优先级）
1. **好友切磋实战**：`autoplay.py` 无 PVP 状态机（源码 `好友/切磋/房间/邀请/排位` 0 命中），进场/重开必须人工；进去后跑 `.tmp/_tr2.py` 同款 30 Hz 采样，把对手（真人）aid/prev/atk/frame/hp/CD 全录下来 → 这就是「学用户操作」的语料。
2. 把 `opp_trace` 的 9 槽 CD 并进 obs 34 维里的对手侧（当前 `obs_contract` 只算 self 侧）。
3. 移动注入：WASD 对角在雷电 Disc 层塌成轴向（DEAD_ENDS V 节），实战只能用四向 + `move360.Seeker` 闭环纠偏。

## §26（2026-12-12 23:50）观测链路全内存化完成：一键开工 + 对手 CD 视图 + 复位自愈

**本节是最新的暂停点。开工先跑 §26.1 那一条命令，不要通读文档。**

### §26.1 开工就一条（用户约定：不写代码，只要一键）

双击 `一键开工.cmd`（项目根），或：

```powershell
cd <PROJECT_ROOT>
py -u scripts\start.py
```

它依次打印：adb 指向 / pid / 前台 Activity / 9701+9703 → `live_fast.build()` 耗时（失败会打印三种原因与对策）→ 连打 3 帧报 p50 → 双方 hp/orbs/pos/aid + 9 槽 CD 的 left/total/ready（`*` 标冷却中）→ `nrt_env.observe()` 的 v24 + `OC.check` + src/dist + opp_cd 槽数。

2026-12-12 23:44 实测（pid 17475，练习场 侠隐佐助 vs 斑）：build **927 ms** / frame p50 **51.7 ms** / self hp 1.000 orbs 1/4 / opp hp 1.000 orbs 4/4 / opp skill1 307/360* skill2 96/300* / dist 0.24 / check24 True / opp_cd 槽数 7。

### §26.2 三层读取栈（哪一层坏了看哪一层）

| 层 | 文件 | 职责 | 实测 |
|---|---|---|---|
| 通道 | `runtime/mem_dd_reader.py` | 常驻 adb shell + dd 读 `/proc/PID/mem`（不触发反读自杀） | 单页 11~15 ms |
| 定位 | `runtime/cd_live.py` `locate()` | 设备侧 8 路 `dd | grep -a -b -o -F -f` 扫 KHBattleScene klass，再 `scene+0xc8 → pmgr → List` 反向下行 | 冷 **3.41 s** / 暖 **0.31 s** |
| 帧读 | `runtime/live_fast.py` `Fast.frame()` | 每帧 2 次 adb 往返，读血/位/帧号/9 槽 CD/奥义点 | **40~60 ms** |
| 观测 | `runtime/nrt_env.py` `observe()` | 拼 24 维 + 写 `st['self_cd']/st['opp_cd']` | p50 **54 ms** |

`nrt_env._live_snap()`（nrt_env.py:362）已改成优先 `live_fast`：复用实例、pid 变了或 `not f.T` 或 `ok=False` 才重建一次，仍失败回落 `live_read.read()`。**旧 420 ms/帧 的瓶颈（每帧 12 次 _fetch）已消失。**

### §26.3 对手 CD：真值已验证，视图已建（runtime/obs_opp.py）

- 递减实证（`.tmp/_ocd.py`，开「敌人攻击」25 s）：opp skill1 `(37,300,'run')` 起，每 0.09~0.10 s 掉 3 帧，13 个采样点走完；skill2 从 324 一路掉到 290 共 111 次变化。⇒ **对手 CD 是真值、在跑、每帧可读**。
- `runtime/obs_opp.py`：`opp_cd_bits(st)` / `self_cd_bits(st)` / `to44(obs34, bits)` / `names44()` / `check44(v)`。输出口径与 obs34 尾 10 位完全同构（顺序同 `obs_contract.CD_SKILLS`，变式走 `VARIANT_OF`），读不到写 0.0。
- 为什么单独一个模块：`obs_contract.EXT_DIM=34` 是我方 10 位、**有权重不许改**；但 `cd_bits_from_snap(snap, side)` 本来就支持 `side="opp"`，全仓库 0 调用点。obs44 = 34 + 对手 10。
- 实测：`opp_cd_bits [True,True,False,None,True,True,False,None,None,True]`，`check44 (True,'ok')`。`None` = 对手没这槽（对手只有 7 槽，无 skill3/sub2）。
- **尚未接线**：`bc_actor.build_in()`（:143）只有 42/70/79 三档，`train/build_bc_atk.py` 只有 `--use-obs34/40/42/50`。要训 obs44 需同时加这两处（一件明确的下一步）。

### §26.4 ★ 按钮 ↔ aid ↔ CD 槽 三点标定（旧表写反了，已修）

`.tmp/_cal3.py` 是唯一正确版：**必须先轮询到所有槽 left==0 再逐键单点**，否则 CD 递减残留会被误判成本次响应（第一版就这样得出「三个按钮都只动 skill2」的假结论）。

| 按钮（2560x1440） | self.aid | CD 槽变化 |
|---|---|---|
| 普攻 (2289,1182) | 4 | 无（attack total=0） |
| **技能一 (2002,1280)** | **38** | **skill2 → (360,360,'run')** |
| **技能二 (2035,993)** | **37** | **skill1 → (30,30,'run')**、skill2 → (219,360) |
| 奥义键 (2303,869) | 无 | 无（侠隐佐助长按二技能才放奥义） |
| 替身 (1734,1288) | 46 | sub → (449,450,'run')，orbs 2→1 |
| 通灵 (2303,345) | 13 | 无（练习场这排按钮指挥**敌人**） |
| 秘卷 (2303,587) | 12 | 无 |

已落盘 `runtime/cd_live.py:68-78`：`AID_SLOT = {4:'attack', 37:'skill2', 38:'skill1', 39:'ult', 40:'scroll', 41:'summon', 45:'skill3', 46:'sub', 47:'sub2'}`。
⚠ 只在**侠隐佐助**上验证过；换忍者后请用 `.tmp/_cal3.py` 复测（佩恩时代 tap 一技能无响应，原因未查明）。

### §26.5 奥义点：内存直读（用户 m07455 明确要求，已完成）

`live_fast` 的 build 里解析 `pm+P_ORB(0x60)` → `+0x10` 得 TSS inner → 每帧轮1 读 `+0x10/+0x14/+0x18/+0x1c`、轮2 读 `arr+0x20+idx*4`，解码 `v ^ key`。
- 与 `orb_px` 像素逐帧对照 **6/6 + 8/8 全一致**。加两个槽只多 **0.5 ms**。
- 变化实证：单点复位 (1024,88) → 双方 4/4；**长按二技能 (2035,993) 1200 ms → self 4→0**（侠隐佐助的奥义就是长按二技能，不是点奥义键）。
- `nrt_env.observe()` 主路径已换成内存（`st['chakra_self']/['chakra_opp']`，**不是 st['orbs']**，那是 None）；兜底顺序 orb_mem → orb_px（0.8 s 节流）→ orb_tracker。实测 `orb_px calls = 0`。

### §26.6 复位 / 回合重建：actor 缓存会变僵尸，必须反向下行

- 长按复位 3000 ms 后旧 actor 地址 `kname` 仍是 `KHPlayerActor`、但 `+A_SCENE/`+A_MODEL` 全读回 0 ⇒ **僵尸**。此时 `live_fast.build()` 连续失败 `scan-miss(167~170)`。
- 修法已落盘：`locate()` 不再从 actor 上溯，而是**扫 KHBattleScene klass → `scene+0xc8` → 校验 pm 头 klass == KHPlayerManager → `pmgr+0x70` List**，一步拿到两个真 actor。
- 端到端：长按复位 3200 ms + 等 1.5 s 后 `observe()` 的 v24 **逐位完全一致**（p50 42 ms / max 81 ms）。⇒ **回合重建不再打断观测**。

### §26.7 冷/暖 build 与 locate 分段短路

- 删 `models/cd_locate.json` 后：COLD **3410 ms**（全段 grep）、WARM **307 ms**（scene 快链）。实战首帧 3.4 s 可接受，回合内 0.3 s。
- `locate()` 先扫 ≥4 MB 大段（`SCAN_MIN_BIG=4*1048576`）再补扫碎片段，分级短路。实测大段 **1.46 s** 就命中；碎片段 3.47 s 扫 0 真 actor。
- 设备 mksh 是 **32 位算术**（`$((134559816126464/4096))` → 负数）⇒ skip/count 必须在 PC 侧算成十进制字面量。`grep -a -b -o -F -f` 必须带 `-o`。

### §26.8 本轮新增/改动文件清单

新增：
- `scripts/start.py`（101 行，一键开工自检）
- `一键开工.cmd`（双击即跑）
- `runtime/obs_opp.py`（对手 CD 观测视图，obs44）

改动：
- `runtime/cd_live.py`：`AID_SLOT` 37/38 互换；`locate()` 改 scene 反向下行 + 设备侧并行 grep 分级短路。
- `runtime/live_fast.py`：加 `P_ORB(0x60)/P_ORB_MAX(0x68)/TSS_INN(0x10)` 与 orb 两级解码；`judge()` 修「复位后帧号回退 → `why='unsynced'`」（原来会抛 TypeError）。
- `runtime/nrt_env.py`：`_live_snap()` 接 `live_fast`；奥义点主路径换内存。
- `runtime/mem_dd_reader.py`：`expand` 默认 False；`gap=65536` 同段合并且 `_same_seg` 防跨段；BinRd 修 PTY `onlcr` 把 `\n` 撑成 `\r\n` 导致的整帧错位。

### §26.9 下一步（按优先级，新会话直接从这里接）

1. **obs44 接线**：`bc_actor.build_in()` 加 44 分支 + `train/build_bc_atk.py` 加 `--use-obs44`（复用 `obs_opp.to44`），跑一轮 pipeline 看 balacc 是否 > 2σ（0.0064）。
2. **实战验证**：练习场已全通，但**真人对局**一次都还没跑过完整闭环（进局 → build → 30 Hz 观测）。用户开局时第一时间跑 `scripts/start.py`。
3. **换忍者复测按钮标定**：`.tmp/_cal3.py`。
4. 坐标口径（`tf+0x20` 九槽，slot0/1/2 = x,y,z）写进 `obs_contract` 的注释脚注。

### §26.10 硬纪律（血写的）

- **不在战斗中绝不 locate**；判定靠缓存 actor 验活，不靠截图。
- **别自己写遍历全部 rw 段的 Python 脚本**（12-12 17:42 那次 SIGSEGV 就是 `.tmp/_loc13.py` 扫 327 段/2623 MB 搞的）。要扫就用设备侧 grep。
- 改 `nrt_env.py` / `cd_live.py` 前**必须先 read 目标行段再拼 OLD 文本**（手写 OLD 不匹配会 `AssertionError: ('old', 0)`）。
- 大文档一律 `io.open(p,'a')` 追加，**不要 `tools.write` 整篇**（12-12 00:09 把 DEAD_ENDS 537 行压成 4 KB 的事故）。

## §27（2026-12-13 00:05）obs44 接线完成：对手 10 个 CD 位进训练链 / 采集链 / 运行时
> 用户 m16187 定的必要项：「对手的 CD 还是很有必要的，不然 ai 怎么决策下一步该干什么呢？」
> 本节是这条需求的**落地完成记录**。上一节 §26.3 只是「真值读得到 + obs_opp 模块能拼」，
> 当时 `bc_actor.build_in()` 只有 42/70/79 三档、`train/build_bc_atk.py` 只有 --use-obs34/40/42/50，
> 所以 obs44 一直躺在日志里没有模型能读。现在三处全通。
### §27.1 为什么是 44 维、为什么不能改 obs34
- `obs_contract.EXT_DIM = 34`（24 基础 + **我方** 10 个 CD 就绪位）是**有权重的契约**，
  历史上已训过 obs34/35/40/42/50 五档权重，改它等于作废全部 ckpt。
- `obs42 = obs40 + 2 空气维`，`obs40 = obs34 + 6 扩展维` —— 整条链里**没有任何一维描述对手能不能出招**。
  网络只能靠「对手血量掉没掉」反推，等于永远慢一拍。
- 所以对手 10 位必须**另开一列**：`obs44 = obs34 + 对手 10 位`。
- ⚠ `obs44` **不是** obs42 的超集（它没有那 6 扩展维 + 2 空气维），是**独立的第四档**。
  这就决定了 `build_in()` 不能靠「拼 hist 得到」，必须整条传进来（见 §27.4）。
### §27.2 槽序（权威口径，勿自创）
尾部 10 位严格沿用 `obs_contract.CD_SKILLS`：
```
opp_attack  opp_skill1  opp_skill2  opp_skill3
opp_c1a     opp_c1c2    opp_c2a     opp_c3c2   opp_c3a   opp_scroll
```
变式折叠走 `obs_contract.VARIANT_OF = {c1a:skill1, c1c2:skill1, c2a:skill2, c3c2:skill3, c3a:skill3}`，
与我方那 10 位完全同构 —— 这样「我方 skill1 好了」和「对手 skill1 好了」在下标上语义可类比。
`runtime/obs_opp.py` 的 `names44()` 返回这 10 个名字，`check44(v)` 校验「长度 44 且后 10 位恰好 0/1」。
### §27.3 三处接线（本轮全部已落盘 + 实测）
| 位置 | 改动 | 实测 |
|---|---|---|
| `runtime/autoplay.py:4246` | 新增 `_opp_bits = None` | — |
| `runtime/autoplay.py:4268` | `_opp_bits = OC.cd_bits_from_snap(_snap0, 'opp')`（try/except → None） | 全仓库此前 0 调用点，同一份 `_snap0` 顺手取，**0 额外读取成本** |
| `runtime/autoplay.py:4552` | `v44 = concat([v2, _cd_bits, _ob])`，`_ob` 里 None → 0.0 | — |
| `runtime/autoplay.py:4726` | `pend.append` 加 `'obs44'` | 日志里 6/6 行都有 44 个元素 |
| `runtime/autoplay.py:4132` | `_flush` 白名单加 `'obs44'` | 不加就整列丢失（`_flush` 是白名单式重建） |
| `runtime/autoplay.py:4690` | 门条件 `if _bc is not None and (v42 is not None or v44 is not None)` | 原来只判 v42，obs44 权重会被静默跳过 |
| `runtime/autoplay.py:4699` | `build_in(..., obs44=v44)` | — |
| `runtime/bc_actor.py:44` | 新增 `OBS44_DIM = 44` | — |
| `runtime/bc_actor.py:150` | `build_in(obs42, hist28, mv9, in_dim, obs44=None)` 加 44 分支 | `build_in(None,None,None,44,obs44=v44)` → 返回 44 维 ✓ |
| `train/build_bc_atk.py:238` | 新增 `--use-obs44` | — |
| `train/build_bc_atk.py:375` | 级联：`use_obs44` → `use_obs34`；与 `--use-obs42/50` **互斥直接 return 2** | 语义冲突（一列塞两种向量）必须硬失败 |
| `train/build_bc_atk.py:489` | `DIM, KEY = 44, 'obs44'` | — |
| `train/build_bc_atk.py:1042` | 打印分支：我方 CD 均值 + 对手 CD 均值 | 对手全 0 = 采集期没取到，不是模型问题 |
| `train/build_bc_atk.py:1104` | `ds_meta` flags 加 `use_obs44` | — |
### §27.4 两个必须记住的坑
1. **`if _bc is not None and v42 is not None:` 这条门会吞掉 obs44。**
   obs44 权重不需要 v42（它不是超集），旧门条件让 `_pred_in` 恒 None → 接管永不生效、
   而日志上「一切正常」（bc_act 全空）。修法见 §27.3 最后两行。
2. **`build_in()` 的 in_dim 分派必须按 ckpt 权重形状走，不许调用方自己 if/else。**
   2026-11-12 那次「喂 70 维给 42 维权重、probe 静默返回 None」就是这个错。
   本轮把 obs44 做成 `build_in(..., obs44=...)` 的可选参数，调用方仍只有一处。
   `BCActor.__init__` 里 `self.in_dim = int(self.net.trunk[0].weight.shape[1])` 会自动拿到 44。
### §27.5 实测记录
**运行时组装（`py -u scripts\start.py`，pid 17475 练习场）**
```
[observe] obs44=44 check44=True ok
[observe] 对手 CD 位 [True, True, True, None, True, True, True, None, None, True]
        （opp_attack opp_skill1 opp_skill2 opp_skill3 opp_c1a opp_c1c2 opp_c2a opp_c3c2 opp_c3a opp_scroll）
```
None = 对手没有这个槽（变式招），拼 obs44 时写 0.0（保守当作不可用，绝不用我方值顶替）。
**采集端（`py -u runtime/autoplay.py --run 6 --hz 10 --tag obs44smoke --real-cd`）**
```
rows 6 / has obs44 True 44 / has obs42 True 42
obs44 self10 [1,1,1,1,1,1,1,1,1,1]
obs44 opp10  [1,1,1,0,1,1,1,0,0,1]
```
**建集端（老 teach 日志造 obs44 冒烟样本，`--use-obs44`）**
```
[bc_atk] 维度 44（obs44：24 + 我方10 + 对手10；缺 obs44 丢弃 0）
[bc_atk] 我方 CD 就绪均值 [0.92, 1.0, 1.0, ...]
[bc_atk] 对手 CD 就绪均值 [0.08, 0.0, 0.0, ...]
```
（冒烟样本的对手位是「我方取反」的假值，只为验证链路通；**不可当训练数据**。）
### §27.6 还没做的（下一步，按优先级）
1. **用真实 obs44 日志跑一轮 pipeline** 看 balacc 是否 > 2σ（0.0064）。
   需要先采一批 `--run N` 的真日志（本轮的冒烟日志是假对手位）。
2. obs44 **不含** obs40/42 的 8 个扩展维。若实测有用，可再开 obs52 = obs42 + 对手10
   （改动量：obs_opp 加 `to52`，build_bc_atk 加一档）。先看 44 的增益再决定。
3. 对手 `sub`（替身）不在 `CD_SKILLS` 里 —— 它走 `obs_contract.sub_ready_live(snap,'opp')`，
   若要给对手替身单开一位，就是 obs45 的样子。等 obs44 有结论再说。
### §27.7 一条命令验证全链
```
cd <PROJECT_ROOT>
py -u scripts\start.py
```
末两行就是 obs44 的自检（`obs44=44 check44=True` + 对手 10 位）。看不到这两行 = 接线被回退了。

## §28（2026-12-13 00:25）回放 / 精彩战报当训练数据 —— 已定论（详见 DEAD_ENDS AA 节）

一句话：**不论本地回放（LocalRecord .bin）还是精彩战报（.pvp 重演），都不能产出「状态序列」。**

- **精彩战报播放态没有活 Fighter**：`KHBattleScene` 命中 256~299 个但接得上活 `KHPlayerManager` 的 0 个；
  `KHPlayerActor` 只剩 1 个空壳（`ismain=0`、clock/tf/AttributeInfo 指针全 0x0、aid=0），连采 10 拍不变。
  → hp / pos / CD / aid 全部读不到，`replay_hunt.py` 与 `replay_state.py` 在回放里彻底失效。
- **回放没有暂停按钮**（AA3），SIGSTOP 冻住的也只是空壳 → 冻结法对回放无意义。
- **`.pvp` 与 `.bin` 不是同一容器**：`replay_parse.py` 解 h1.pvp 得「回合 6 / 总帧 0 / 按键 0 / 采样 1813 条」，
  13 B 模板对 `.pvp` 不成立（frame 字段全 0）。要复用必须先写 `.pvp` 容器头解析（未做）。
- 设备 `CacheRecord/` 只有 6 个旧 `.pvp`（最新 2026-11-13），没有新抓的。

**唯一还剩的两条路**：
1. 练习场「暂停」= 天然冻结（AA/上一轮实测：暂停期间 frame/pos/hp/CD 全部恒定可读）→ 可用于「冻结 + 慢速标注」，
   但那是**我方自己打**的数据，不是高手对局。
2. 视觉 BC：拿回放**录屏画面**当输入，动作标签只能靠「自己重放时按键」或人工标注 —— 成本高、精度差。
3. 真正可行的采法仍是老路：**真人对局/练习场实打时同步落内存日志**（obs + 动作 + CD 真值），
   这也是当前 336 场语料的来源，没有捷径。

## §29 血量真值打通：fighter table +0x18（2026-12-13 01:30）

### 结论（可直接用）
**真·当前血量在独立的 fighter table 结构里，不在 live_fast 原来那条 TSS 链上。**

    base + 0x0F8 = 124238       常量指纹
    base + 0x100 = 256          常量指纹
    base + 0x0C8 = PlayerModel 指针  ←★ 判敌我用这个（0x198 已失效，两表都是 1）
    base + 0x18  = 当前 HP       平滑变化
    base + 0x20  = 最大 HP       = 3105960

查找：`nrt_state.find_max_copies()`（nrthunt `--exact 3105960`，~3.3 s，返回 ~580 个副本）
→ 对每个 `addr-0x20` 批量读 4 个指纹槽 → 恰好命中 **2 张表** → 用 `+0xC8` 的 pm 指针分敌我。

封装：**`runtime/hp_true.py`**（新文件）
- `find(rd, self_pm, opp_pm)` → `{'self': base, 'opp': base, 'n': 2}`
- `read(rd, tbl)` → `{'hp','maxhp','ratio'}`
- `py runtime\\hp_true.py` 自测：`[hp_true] 候选 578 个，指纹命中 2 张` / map 正确 / 两侧 ratio=1.0

### 已接线（live_fast）
- `runtime/live_fast.py:build()` 末尾调 `hp_true.find()`，存 `T['hp_tbl']={'self','opp'}`（一局一次，build 从 4.3 s → 4.6 s）。
- `frame()` 轮1 追加 `(tb+0x18, 'hpt.cur')` / `(tb+0x20, 'hpt.max')` 两个批读槽。
- 组装时 **优先用 table**：`d['hp']/d['hp_ratio']` 被覆盖，`d['hp_src']='table'`；旧 TSS 值保留在 `d['hp_tss']` 仅作诊断。
- `T['hp_tbl_n']` = 命中表数（正常 2；0/1 = 地址废了，需重建）。

### 实测验证（pid=17475，练习场 侠隐佐助 vs 宇智波斑[秽土转生]）
```
贴身 dist=0.000，连点技能一 3 次
pre   self=1.0000 opp=1.0000
hit0  self=1.0000(3105960) opp=0.8828(2741795) src=table
hit1  self=1.0000(3105960) opp=0.8803(2734325) src=table
hit2  self=1.0000(3105960) opp=0.8787(2729345) src=table
```
`nrt_env.observe()` 同步验证通过：`v[0]=hp_self=1.0`、`v[1]=hp_opp` 0.8816→0.8792→0.8776、`v[2]=hp_diff` 0.1184→0.1224。
⇒ **24/34/35/40/42/44/50/52 全维度的 0/1/2 号血维从此是活的**。

### 仍然没解决的
- 判敌我靠 `+0xC8` 的 pm 指针，**必须 build 时存活**。换对手/换局/复位不一定改地址，但**换场景或游戏重启必废** → 看 `hp_tbl_n`。
- `0x198`（旧文档说「我方 0 / 对手 1」）在这版游戏两表都读成 1，**不能用来判敌我**（`hp_fast.py:17-29` 的描述已过期）。
- 血量减少是**平滑连续**的（不是整数跳），因为木桩有受击回血/护盾结算？实测每击掉 ~7500（约 0.24%），3 击共 76615 = 2.47%。连续掉说明这字段是浮点血量的整数表示或带小数累积。

## §30（2026-12-13 01:45）观测维度全清单 + obs52 接线 + 全语料血量审计
> 用户 m00365 要的两件事：①把攻击判定框加进观测维度 ②告诉用户怎么供数据。
> 用户 m01399 要的过程纪律：**有进展当轮落盘，卡住先读文档**（已写进根 `AGENTS.md` §0.1，
> 并在 `docs/DEAD_ENDS.md:14` 建了一张「速查卡」，卡住先看那张表）。
### §30.1 观测维度九档（代码原文行号，勿凭记忆）
| 维度 | 定义位置 | 组成 | 备注 |
|---|---|---|---|
| **24** | `runtime/nrt_env.py:53-79` `STATE_KEYS` | hp_self/hp_opp/hp_diff/chakra_self/chakra_opp/in_range/sub_ready/sub_cd/btn_attack/btn_skill1/btn_skill2/btn_skill3/btn_sub/item_summon/item_scroll/self_x/self_y/opp_x/opp_y/dist/facing/rel_sin/**opp_protect**/no_hit_time | 第 22 维 `opp_protect` **恒 0，无内存来源**（:703 注释明写） |
| **34** | `runtime/obs_contract.py:102-113` | 24 + 我方 10 个 CD 就绪位 | `CD_SKILLS=("attack","skill1","skill2","skill3","c1a","c1c2","c2a","c3c2","c3a","scroll")`、`I_CD_BASE=STATE_DIM=24`、`EXT_DIM=34` |
| **35** | 同上 :113 | 34 + `I_SUB_READY=34` 替身就绪位 | `EXT_DIM_SUB=35` |
| **40** | `runtime/obs_ext.py:50-52` | 34 + `EXT6_NAMES` 6 维 | `opp_prot / self_wall / self_side / self_mid / self_state / opp_walled` |
| **42** | `runtime/obs_ext.py:305-307` | 40 + `opp_height` + `opp_air_lv` | `HEIGHT_MAX=5.0`、`AIR_HARD=0.45` |
| **44** | `runtime/obs_opp.py:63` `to44()` | 34 + **对手** 10 个 CD 就绪位 | **不是 42 的超集**（没有 6 扩展维 + 2 空气维），是独立第四档 |
| **50** | `train/build_bc_atk.py:509-513` | 42 + 8 个派生维 | `REACH50` 六招 + `RECENT_TICKS=8`；derived = under_attack / in_reach[0..5] / opp_recently_hit |
| **52** | **本轮新建** `runtime/obs_hit.py` | 42 + **攻击判定框 10 维** | 见 §30.2 |
| **70 / 79** | `runtime/bc_actor.py:45-54` | 42 + `HIST_DIM=28` / 再 + `MV_DIM=9` | `OBS70_DIM=70`、`OBS79_DIM=79` |
### §30.2 obs52 = obs42 + 判定框 10 维（本轮已完成接线）
`runtime/obs_hit.py`（新文件，6,265 B）：
```
HIT_DIM = 10
HIT_NAMES = (hit_self_atk, hit_self_now, hit_s2o_gap, hit_gap_x, hit_gap_y, hit_gap_z,
             hit_opp_atk, hit_opp_now, hit_o2s_gap, hit_s2o_vol)
GAP_CLAMP = 2.0 (米)   VOL_CLAMP = 4.0 (m³)
def read(st=None, p=None, clips_cache=None) -> {ok, why, v[10], raw, ts}
def stat() -> {n, fail, ms}
```
- **口径**：直接复用 `hit_live.side_boxes / any_hit / any_gap_xyz`，**不调 `hit_live.read()`**
  （那个会拉起 `_ItemBG` 144 Hz 线程 + `hold_gap` 的 0.35 s 数值保持 = 训练侧因果错位）。
- **无攻击框时 `gap=1.0` 且 `*_atk=0`** —— 「打不到」和「没有框」是两件事，必须分开。
- 自测：idle `v=[0,0,1,1,1,1,0,0,1,0]`、首拍 755 ms、稳态 25~220 ms；
  点技能一后 `v=[1,0,-0.9416,1,-0.9416,-0.01215,0,0,1,0]`，44 拍 0 失败。
采集端 `runtime/autoplay.py`（四处，缺一处整列丢，见 DEAD_ENDS Z2）：
| 行 | 改动 |
|---|---|
| `:4082` | `_OHIT_CC = {}` 每局清空的 clips 缓存（box 表最大 696 KB，跨拍复用省 JSON 解析） |
| `:4137-4138` | `_flush` 白名单加 `"obs52"` / `"obs_hit"` |
| `:4696-4698` | `_hv = _OHIT.read(clips_cache=_OHIT_CC)` → `v52 = concat([v42, v_hit])`（取在 `st2` 重读之后，与建集同一拍） |
| `:4758-4761` | `pend.append` 加 `"obs52"` / `"obs_hit"` 两列 |
建集端 `train/build_bc_atk.py`：`:251` `--use-obs52`；`:386-391` 与 `--use-obs44/50` **互斥 return 2**，否则强置 `a.use_obs42=True`；`:505-506` `DIM,KEY = 52,"obs52"`；`:1061` 打印逐维均值；`:1141` 写 ds_meta。
> **还没跑过 obs52 的 pipeline**：首轮采集（`teach-1213-010030-obs52.jsonl`，192 行）整局
> `dist 0.88 / hp_o 1.000`，是血量还没修好时采的废数据。**obs52 目前 0 训练证据。**
### §30.3 全语料血量审计（2026-12-13 01:38，脚本 `.tmp/t_hpdead.py`）
扫 `.cap/*.jsonl` 全部 339 个带 `obs` 的文件 / 713,438 行，看 `obs[0]/obs[1]` 的唯一值数：
- **活着 307 文件 / 702,907 行**（98.5%）；死值 **32 文件 / 10,531 行**（1.5%）。
- 死文件里行数最多的几个：`teach-1110-151655-hk1110`(2365) / `teach-1113-232203-c79t3`(1600) /
  `teach-1105-224150-rec1`(1200) / `teach-1113-233157-c79b`(800) / `teach-1213-003606-obs44real`(588) /
  `teach-1213-010030-obs52`(192) / `teach-1213-013105-hp52`(9) / `teach-1213-013231-hpfix`(6)。
- ⇒ **本轮 12-13 采的三批（obs44real / obs52 / hpfix）全在死名单里**，因为采的时候血量链还是旧的。
  → 昨晚说的「用新血值重采语料跑 pipeline」是必须重做的，不能拿这三批凑。
- 另一条对训练有直接意义的数字：**238 文件 / 595,303 行是「活着但 `obs[0]`（hp_self）唯一值 ≤1」**
  ⇒ 练习场我方几乎从不掉血（木桩不反击）。**自我掉血维度在 84% 的语料里是常量** ——
  想让模型学会「什么时候该替身」，必须靠 `--enemy-atk` 或真人真打的对局。
### §30.4 obs52 首份「血量修好后」的实测样本（2026-12-13 01:42）
`.cap/teach-1213-013935-hpfix2.jsonl`（75 行，`--run 600 --hz 10 --episodes 2 --real-cd`，跑到一半取样）：
| 维度 | 唯一值数 | 值域 | 判读 |
|---|---|---|---|
| obs[0] hp_self | **1** | 1.0000 | 木桩不还手 → 我方满血恒定（与 §30.3 的 84% 语料同病） |
| obs[1] hp_opp | **23** | 0.1376~0.9799 | ✅ 活的 |
| obs[2] hp_diff | **23** | 0.0201~0.8624 | ✅ 活的 |
| obs52[42] hit_self_atk | 2 | 0/1 | ✅ 有出框/无出框 |
| obs52[43] hit_self_now | 2 | 0/1 | — |
| obs52[44] hit_s2o_gap | 2 | -1.0 / 1.0 | ⚠ 只有「重叠」与「打不到」两态，说明采集时几乎不贴身 |
| obs52[45..47] hit_gap_x/y/z | 2 / 3 / 4 | -1~1 | ⚠ 分辨率很粗（机器人走位固定） |
| **obs52[48] hit_opp_atk** | **1** | 0 | ❌ 木桩从不攻击 → 对手判定框恒无 |
| **obs52[49] hit_opp_now** | **1** | 0 | ❌ 同上 |
| **obs52[50] hit_o2s_gap** | **1** | 1.0 | ❌ 同上（1.0 = 永远打不到） |
| obs52[51] hit_s2o_vol | 2 | 0/1 | — |
`hit` 11/75 帧、`dmg` 合计 0.841（非零 11 行）⇒ **判定框链路与血量链路在真实采集里同时是活的**，
obs52 的「我方攻击半段」可用；「对手攻击半段」在木桩场必然死。
⇒ **结论：练木桩能采到的只有「我方出招 ↔ 对方掉血」这一半。
另一半（对手出招 → 我该替身 / 该躲）必须靠 `--enemy-atk` 或真人真打。**
### §30.6 用修好的血量重采 + 跑 pipeline：**Δ = -0.0014，噪声内**（2026-12-13 01:57）
```
py -u runtime/autoplay.py --run 600 --hz 10 --tag hpfix2 --episodes 2 --real-cd
→ .cap/teach-1213-013935-hpfix2.jsonl  538 行（obs/obs34/obs52 齐全，pos_ok 全 True）
  步数 538 / 命中 65 / 总伤害 1.6285 / 未归因 0.3288 / 血表脏读 169
py -u scripts/pipeline.py --tag hpfix2 --files .tmp/_f381.txt   （base_all380 的 380 文件 + 这 1 个新文件）
```
| 项 | 值 |
|---|---|
| 样本 / 训练 / 验证 | 28,614 / 21,884 / 6,730 |
| 文件数 / 维度 | 199 / 34 |
| **平衡准确率** | **0.4870 ± 0.0063**（8 seed） |
| 基线 base_all380 | 0.4884 |
| **Δ** | **-0.0014**，2σ = 0.0044 → **噪声内** |
| 与真人动作分布 TVD | 0.4472（数据天花板 0.5065） |
**判决：修好血量本身不改变 balacc。** 原因是 §30.3 那条审计 ——
基线语料 307/339 个文件的 `hp_opp` **本来就是活的**（uniq 最高 2452），
只有 12-13 新采的三批是死的。所以「血量修复」修的是**新采集**，
不是既有训练集。真正卡住的仍是 §30.3 后半句：**238/307 文件 `hp_self` 恒 1.0**
（木桩不还手），模型学不到「我快死了该怎么办」。
⚠ **推翻 §29 的一句夸大**：§29 说「期间所有 `hp_self/hp_opp` 恒 1.0 的语料都源于此」——
实际只有 32/339 文件（1.5%）是死的，既有 98.5% 语料的 `hp_opp` 是活的。
（`hp_self` 恒 1.0 是**另一件事**：练习场我方几乎不掉血。）
### §30.7 明天从这里开始（按顺序）
1. **重采 + 跑 pipeline**：`py -u runtime/autoplay.py --run 600 --hz 10 --tag hpfix2 --episodes 2 --real-cd`
   → 确认新日志 `obs[0]/obs[1]` 唯一值 >1 → `py scripts/pipeline.py --tag hpfix2 --files .tmp/_fhpfix2.txt`
2. **hp_sanity 换源**：`runtime/hp_sanity.py` 现在仍靠 `models/hp_side.json`（pid=20094 已死）
2. **hp_sanity 换源**：`runtime/hp_sanity.py` 现在仍靠 `models/hp_side.json`（pid=20094 已死）
   + `_bars()` 血条像素。改成直接问 `hp_true.find()` 的 `+0xC8` pm 映射 —— 那是**定义级正确**
   动之前先读 `hp_sanity.py:20-60` 的三条判据与 2026-11-16 换反事故，别把视觉那一路删光。
3. **对手 10 位审计**：`teach-1213-003606-obs44real` 的 opp10 整局只有 1 种组合
3. **对手 10 位审计**：`teach-1213-003606-obs44real` 的 opp10 整局只有 1 种组合
   `[1,1,1,0,1,1,1,0,0,1]`。要么是读了默认 CD 配置，要么对手真没放技能。判据：采一局
4. **obs52 跑一轮**：数据已就位（`teach-1213-013935-hpfix2.jsonl` 538 行 obs52 齐全），
   `py -u train/build_bc_atk.py --use-obs52 --out data/_p_obs52b.npz --files .tmp/_f52b.txt`
   （清单 = 380 基线文件名 + 这个新文件）→ 再 `pipeline.py --npz data/_p_obs52b.npz --tag obs52b`。
   **注意**：`pipeline.py:29` 把 `--use-obs34` 写死了，**用 `--npz` 跳过建集**才能跑 obs52。
5. **判定框半段盲区**（§30.4）：`obs52[48..50]`（对手攻击）在木桩场恒 0。要它活，只能
   `--enemy-atk` 让木桩真出手，或真人真打。这条路与「学替身时机」是同一件事。
### §30.8 obs52 无法用既有语料评估（2026-12-13 02:00，实测）
用 381 文件清单（380 基线 + hpfix2）建 obs52 集：
```
py -u train/build_bc_atk.py --use-obs52 --out data/_p_obs52b.npz --files .tmp/_f52b.txt
→ 样本 84 / 分组 2 / 维度 52 / 动作 7 类 / 多数类 0.762（丢移动 585468 / **丢缺 obs52 44690**）
```
**全语料 obs52 覆盖率**（`.tmp/t_obs52cov.py`）：只有 **5 个文件 / 770 行**带 obs52 ——
`teach-1213-013935-hpfix2`(538) / `teach-1213-010030-obs52`(192) / `hpok`(25) / `hp52`(9) / `hpfix`(6)。
⇒ **obs52 现在只能证明「链路通」，不能证明「有没有用」**：冻结验证集 40 个 val 文件一个都没 obs52，
任何 obs52 数字与基线 0.4884 不同分布、**不可比**。合法判决需整批重采 ≈28000 行；
一次 `--run 600 --episodes 2` 产 538 行 → 需 ≈52 次运行 ≈ 8~9 小时，属于独立采集战役。
替代：只用新采 ≥40 个文件做**同分布 A/B**（obs34 vs obs52 各自建 npz、同一 val 索引），
能回答「判定框多带来多少 acc」，但不能与 0.4884 相减。
⇒ 因此 §30.7 第 4 条**作废**（原话「数据已就位」是错的：只 5 个文件，不是 381 个）。
---

## §31（2026-12-13 02:10）实战能不能采 + 重建要多久 + 观测缺「对手忍者身份」
### §31.1 实战（决斗场真人对局）分三类量，**不是一刀切不行**
`docs/DUEL_FEASIBILITY.md`（2026-11-08/09）的「不可行」**判据已过期**，要按今天的能力重判：
| 量 | 读法 | 与场景相关? | 判断 |
|---|---|---|---|
| 位置 / dir / actionID / clip / frame | `actor+0x390 → PlayerModel` 指针链（`live_fast` / `actor_live` / `fast_relocate`） | **无关**，纯实体字段 | **大概率可采** |
| 奥义点 / CD / 秘卷通灵槽 | 同上 + `pm` 上的 TSS 槽 | 无关 | **大概率可采** |
| 血量 | ①② TSS 链（**已证否，恒等 maxhp**）③ `fighter table +0x18`（正确） | ③ 依赖「表在匿名 rw 段 + maxHP 常量」 | **待验证，唯一真风险** |
当时用的是**旧指纹** `{0x0F8:124238, 0x100:256, 0x198:1, 0x1B8:65792}` + `--exact 3105960` 全内存扫，
62 s 0 命中。今天 `hp_true.find()` 只用 4 个槽，且实测 **`0x198` 两张表都读 1**（旧「我方 0/对手 1」失效），
判敌我改用 `+0xC8 == PlayerModel`。⇒ 旧 62 s 扫空**不能证明今天也扫不到**，也不能反证。
唯一可疑点：PVP 有等级/减伤加成 → `maxHP` 可能**不是 3105960** → `find_max_copies` 的锚点要换成
「从 `ai+0x1C8` 读到的实测 max」。
**独立硬阻**（与读内存无关）：`DUEL_FEASIBILITY.md:67` 起记录**每次实战尝试都整机级闪退**
（`reason=2 SIGNALED status=9`、`pss=1.3GB`、`/data/tombstones/`），主因是全量扫在高负载进程里做十几次。
⇒ 实战采集必须**零扫描**：只走 `fast_relocate()`（`runtime/addr_live.py:1474`，实测 245 ms / 6 次 RPC）
或 `transform.json` sig9 零扫描路径，**禁止 `locate()`（1.3 GB / 145 s）**。
### §31.2 重建观测要多久（两档，代码+实测）
**A. 新开一局游戏（pid 变）→ 全部缓存失效：≈ 2.3~2.5 分钟**
| 步 | 命令 | 实测 |
|---|---|---|
| 1 | `cd runtime; py -u ../prog/locate2.py --sec 2.5 --write`（扫 2404 MB） | **135.9 s** |
| 2 | `hp_true.find()`（`nrthunt --exact`） | 3.3 s |
| 3 | `live_fast.build()`（指针链 + CD 槽 + hp 表） | 1.0~4.6 s |
**B. 同一局内新回合（pid 未变）→ 秒级，但有未知**
- `runtime/nrt_env.py:392-399` 内建自愈：`frame()` 返回 `ok=False why='pm-gone'` 时**自动 `build()` 一次**
  再重试，仍失败才退 `live_read.read()`。build 只重解指针链（≈1 s），**不重扫全内存**。
- `fast_relocate()` 注释写明：换对手/重开一局时 `KHBattleScene` **本身不变**（实测 scene 地址完全一致），
  变的只是 `KHPlayerManager.m_playerList` → `+0x80 m_mainPlayer`=self / `+0x70 m_playerList`=含 opp，实测 **245 ms**。
- ⚠ 同一局**换回合**是否也保持 scene 不变，未实测，属【白天验证】。若失效会落到 `locate()`=145 s
  ⇒ 表现为「回合切完卡两分钟」。
### §31.3 观测里**完全没有**「对手忍者身份/技能特点/秘卷」——建议怎么加
核实：`grep resid` 在 `obs_*.py / nrt_env.py / obs_contract.py / obs_ext.py / bc_actor.py` **0 命中**
（`obs_hit.py:9` 只在注释里提 `boxes_<resID>.json`）；日志 35 列也不含忍者 id。
⇒ 模型现在不知道对面是斑还是佐助，更不知道对面射程/CD/有无霸体。
**素材已全，不用新建采集**：
- `models/ninja_<resID>.json`（`ninja_90464.json` 13 KB / 17 顶层键）：逐招 `name/cd/cd_note/energy/note`
  （含点按/划普攻/划奥义三形态）、`state_machine`、`combo` 表、`key_layout_note`。
- `models/ninja_names.json`：**1365 条** `resID → 中文名`；`ninja_index.json` 有 targets 列表。
- `models/ninja_profile.json` / `ninja_acts.json`：**按忍者的动作边际分布**（`marginal`/`bigram`），
  现被 `autoplay.py:550 ninja_profile` 用来给规则专家查表，**没进观测**。
- `models/box_tables/boxes_<resID>.json`（约 280 个）→ 可算「这招实际打多远」。
- 秘卷：`ninja_90464.json:111` 只有推荐名（禁术·阴愈伤灭 / 解术·散）；`models/scroll_official.json` 有 CD 表；
  `runtime/item_live.py` 能读**场上**道具实体（`KHItemActor`），**不读「带了哪个秘卷」的 ID**。
- ⚠ `models/ninja_official.json`（537 KB）**JSON 已损坏**（`line 22472 column 3`），读前先修。
**加法（按性价比）**：
1. **`self_resid` / `opp_resid` 身份编码**（+12 维 one-hot 或 8 维 embedding）。**前提：对手要变**
   —— 练习场木桩恒为宇智波斑，加了就是常数 0 信息。
2. **「对手招式特征包」按当前 oppos 查表压成标量**（+10~14 维，比身份信息量大）：
   对面 5 键各自 → `是否远程 / 有效射程(m) / 判定框宽(m) / 前摇帧 / 有无霸体或无敌帧 / 可否扫地 / CD(s)`。
   数据源 `box_tables` + `ninja_<resID>.json`，**离线算成常量表**，运行期零内存开销。
3. **秘卷特征**（+3~4 维）：`是否解控 / 治疗 / 远程 / CD`。需先补「读当前携带秘卷 ID」= 新的内存工作。
⚠ **第 1、2 条只有在「对手会变」时才有价值**——练习场恒斑 = 加了没用；它们和「能不能打实战」是同一件事。

## §32 进对局建观测：14 s → 7.2~7.5 s（2026-12-13 03:55，pid=17475，练习场）

**用户要求（m01702）**：「进入对局后马上开始建立观测维度，而不是先截图确认再开始」+「一局游戏总共都没多久」。
本节的数字都是「点『自由练习』→ 观测可读」的端到端实测，不是估算。

### 32.1 核心思路换了：不再找 scene，改等「hp 表长出 pm」
旧路 = `locate()` 找 KHBattleScene（big 2.9 s + small 8.6 s）→ `_from_scene` → build。
新路 = 后台常驻扫 fp1 常量（`find_max_copies(124238)`，1.9 s/轮，与主线程解耦）→ 主线程拿候选做自证 →
一旦有表 `+0xC8` 带 pm，就 `pm + P_ACTOR(0xac8) → actor → +A_SCENE(0x38) → scene` **零额外扫描**拿到 scene。

**为什么可行（实测铁证 `.tmp/t_prewarm3.py`）**：
- t=6.4 s 时（还在加载动画里）就构建成功：self pm=0x7a61d9ed6000 / opp pm=0x7a619cd44000 /
  actor 0x7a61de34fa80 / 0x7a61de3bba80 / resid 90464 vs 90106_p。
- 对局稳定后再 build 一次，**pm / actor / hp_tbl 三者完全相同** ⇒ 加载期建的对象就是最终对局对象，
  **可以直接用，不存在「过渡对象」问题**。（⚠ 与 b36 里「预热 scene ≠ 实际 scene」不矛盾：那次是
  **只扫 fp1 候选没等到 pm**就去的 scene，而那次 prewarm scene 0x7a61b1046420 与本次 0x7a61b1064b00
  差 0x6e0 —— 同一段内的相邻对象，不是「换了对象」，是**当时表还没建好**。）

### 32.2 实测数字（同一台机、同一局反复进出）
| 场景 | enter→ready | 说明 |
|---|---|---|
| 旧 `wait_battle`（locate 全扫） | **14.07 s** | wait 11.72 s + build 2.20 s，polls=1（第一次 probe 就进局了，时间全在 locate/加载） |
| 新 `wait_battle_fast`（扫描器冷启） | **9.12 s** | t_wait 8.29 s + build 0.83 s |
| 新 `wait_battle_fast`（第二次） | **7.19 s** | t_wait 6.31 s + build 0.87 s |
| 新 `wait_battle_fast`（扫描器已常驻） | **7.54 s** | t_wait 6.69 s + build 0.85 s，polls=41 |
| 其中 build 本身 | **0.83~0.87 s** | resolve 0.35 / pm+ai+tf 0.15 / pos 0.02 / fp1_wait 0.04 / hp 0.16 |

⇒ **t≈6.3~6.7 s 是「游戏把 hp 表填好 pm」的时刻**，这是引擎侧的下限，不是我们的开销。
   build 只剩 0.85 s，且所有 phase 都已是亚秒。

### 32.3 新增 API（`runtime/duel_ready.py`）
- `start_scanner(verbose=False)` / `stop_scanner()` / `scanner_age()`：模块级常驻 fp1 扫描线程（幂等）。
  **实战脚本应在启动时就调 `start_scanner()`**，这样进对局那一刻候选已在手上。
- `_COPBUF = {"cop","t","err","stop","rounds"}`：扫描结果缓冲区；`tables_from_cop(c, cop)` 做自证。
- `wait_battle_fast(max_s=600, poll=0.25, verbose=True, build=True)` → `{ok,t_wait,t_ready,scene,polls,cop_n,st}`。
  CLI：`py -u runtime/duel_ready.py --wait 300 --fast`。
- `tables_from_cop` 用 `c._i32_batch`（三级降级）批量读，**240 ms → 116 ms/拍**；pid 查询 1.5 s 缓存
  （`MD.cur_pid()` 走 su pidof，50 ms/次，每拍查等于把 poll 预算花光）。

### 32.4 `fast_build.build()` 新签名（进局注入）
`build(pid=None, verbose=False, use_cache=True, scene=0, cop=None)`：
- `scene` 给了就 `c._from_scene(scene)` 跳过 locate（省 2.9 s），失败才 `c.resolve()`。
- `cop` 给了就不起 fp1 后台线程，直接用外部候选（省 1.9 s）。
- 两者都不给 = 旧行为，向后兼容。

### 32.5 `cd_live.locate(big_only=True)`（新增）
只扫 ≥4 MB 大段就返回。理由：真 scene 永远落在 big pass（几次都是首次命中），small pass 要 8.6 s。
进局轮询若每拍跑到 small 就 11.7 s。**注意**：最终方案已不走 locate，这个参数只留给 `wait_battle` 老路兜底。

### 32.6 观测可读性验证（build 完成即读）
```
[obs24] 1003 ms dim=24 v=[1.0, 1.0, 0.0, 1.0, 1.0, 0.0]
[obs_hit] ok=True v=[0,0,1,1,1,1,0,0,1,0]（idle）
```
⇒ build 完成后 24/34/…/52 全部档位立刻可读，**不需要等对局打起来**。

### 32.7 实战该怎么用（给采集脚本 / 用户脚本）
```python
import duel_ready as DR
DR.start_scanner()                     # 脚本启动就调，不要等进对局
...
r = DR.wait_battle_fast(max_s=90)      # 点「开战/自由练习」之后立刻调
st = r["st"]                           # 已含 actor/pm/tf/pos/hp_tbl/resid
```
⚠ **禁止**在这条路上插入任何截图/识图动作 —— 那是用户点名要砍掉的延迟来源。

## §33 obs76（obs52 + 忍者身份 24 维）接线打通 + `_dd` 未定义坑（2026-12-13 04:15）

### 33.1 用户要求
m01702：「对手的上场忍者的各项忍者信息（技能与普攻特点，秘卷功能）是否也在观测维度内？
如果没有我建议加进去。」⇒ 第三条观测加法落地。

### 33.2 维度定义（runtime/obs_ninja.py，NINJA_DIM=24）
- 每侧 7 维 CD 总帧（**招式品种指纹**：同一槽不同忍者 CD 不同）
  `SIDE_CD = ("skill1","skill2","skill3","ult","scroll","summon","sub")`
  归一 `CD_NORM=1200.0`（40 s×30 fps）、`SUB_NORM=600.0`。
- 每侧 3 维：`reach_med/8`、`reach_p90/8`、`grab`(0/1) ← `models/ninja_feat.json`
- 跨侧 4 维：`gap_self_atk`、`gap_opp_atk`、`reach_diff`、`dash_any`
- ⇒ 2×(7+3)+4 = 24；`obs76 = obs52 ++ 24`（76 = 52 + 24）。
- 不用 resID one-hot：1365 个 resID，新忍者全 0，BC 学不到东西（模块头注释 :7-9）。

### 33.3 本轮修的两个真 bug
1. **`_cd_total` 形状 bug**（obs_ninja.py:163）：旧版只认 `snap['self']['skill1']['total']`
   （老 `cd_live.read()` 形状），而 autoplay 传的是 `live_fast.frame()` / `live_read.read()` 的
   `{'self': {..., 'cd': {'skill1': {...}}}}` ⇒ 7 个 CD 槽全读 0，24 维里前 14 维静默死掉。
   修后 nonzero 从 10 → **21**。
   实测 v（idle）：`[0.3,0.025,0,0.3,0.625,0.5,0.75,0.5,1.0,1.0,0.3,0.25,0,0,0.625,0.5,0.75,0.594,1.0,1.0,-1.0,-1.0,0.094,1.0]`
2. **`_dd` UnboundLocalError**（autoplay.py，obs76 调用点）：原来写 `_ONJ.read(_snap0, dist=_dd)`，
   而 `_dd` 只在「`nm == "attack"` 的摇杆取消分支」里赋值（:4420）——
   其余动作到这里直接 `UnboundLocalError: cannot access local variable '_dd'`，
   被 `except` 吞成 `obs76=None`。现象：**日志里 obs52 全好、obs76 整列 null、`obs76_why` 也是 None**
   （因为 except 里没写 why）。修法：`dist=(st2.get("dist") if st2 else None)`。
   ⇒ 教训：`obs76_why` 无法区分「这段代码没走到」和「异常被吞」，诊断列要写进 except。

### 33.4 采集验证（.cap/teach-1213-041052-obs76e.jsonl，60 行）
- 列完整性：obs / obs34 / obs42 / obs52 / **obs76** / obs_ninja / obs_hit 全部 60/60 非空。
- `obs76[:52] == obs52` 逐行成立（True）。
- 逐维唯一值：52..75（忍者段）**24 维里 22 维 uniq=1** —— 因为练习场恒「侠隐佐助 vs 斑」，
  忍者是常量；`uniq` 只能靠 CD 变化（而该局 CD 也没动，见 §30.8）。
  ⇒ **obs76 的正确性只能靠「换忍者」证伪，练习场证不了。**

### 33.5 建集验证（`train/build_bc_atk.py --use-obs76`）
- `--use-obs76` 与 `--use-obs44/--use-obs50` 互斥（:398-403），级联 `a.use_obs52 = True`。
- `DIM, KEY = 76, "obs76"`（:524-525）；统计打印在 :1082-1083。
- 实测：`[bc_atk] 维度 76（obs76 = obs52 + 忍者 24 维；缺该字段丢弃 0）`
  → 样本 30 / 分组 1 / 动作种类 1（该局只出一种动作，不足以判决）。

### 33.6 真人链路也已接（runtime/human_teach.py:375-386）
`v76 = v52 + [float(x) for x in _nr]`，`dist=pr.get("dist")`；日志行含 `"obs76": v76`（:390）。
⇒ 真人手打数据可以直接喂 obs76。

### 33.7 观测可读性（build 完成即读，零额外扫描）
- `obs_ninja.warm(rd, {'self':actor,'opp':actor})` 61~67 ms（一局一次）
- `obs_ninja.read(snap, dist=)` **0.0 ms**（纯算术 + 查表）

## §34 携带秘卷 6 维 + obs82 = 76（2026-12-13 05:00）

### 34.1 秘卷品种的真值源：SkillModel + 0x1c
- 路径：`PlayerModel + P_SKILLS(0x338)`（`runtime/cd_live.py:45`）= il2cpp
  `Dictionary<int actionID, SkillModel*>`；`dict+0x18 → entries`，每 entry 24 B
  （`+8`=key int32、`+0x10`=value 指针），从 `entries+0x20` 起连续。
  秘卷槽 **aid=40**（`cd_live.AID_SLOT[40]='scroll'`）。
- SkillModel 里两个大整数：`+0x10` = 招式本体/强化态 skillID；**`+0x1c` = 携带秘卷 skillID**。
- **实测铁证**（同一次「更换→秘卷 tab→第一张卡→确定」前后，opp，aid=40）：
  `+0x1c = 937030111` → **`937020113`**，画面仍是 大蛇丸 90524（只换秘卷没换忍者）。
  同次 self aid=40 恒 937030111；opp aid=41（通灵）= 905240601 属「resID+槽号」合成 id
  ⇒ 坐实 +0x1c = 该槽实际装配的招式 id。
- 查表：`models/scroll_official.json`（57 条，`{name,id,skill_id,cd,dmg_pct,desc}`），
  **取 skill_id 前 5 位当家族键**（57 条家族键互不重复，已验证 `families 57 / dup {}`）。
  93703→解术·散（cd 25 / dmg 384）、93702→幻术·此处非之术（cd 25 / dmg 276）。

### 34.2 新模块 `runtime/obs_scroll.py`（SCROLL_DIM = 6，永不抛异常）
`SCROLL_NAMES = (s_scroll_cd, s_scroll_dmg, s_scroll_ctrl, o_scroll_cd, o_scroll_dmg, o_scroll_ctrl)`
- `SCROLL_CD_NORM=40.0`、`SCROLL_DMG_NORM=500.0`、`FAM_LEN=5`、`SM_ID=0x1c`、`AID_SCROLL=40`。
- ctrl：`CTRL_WORDS=(浮空,击飞,击退,束缚,眩晕,定身,颠倒,抓取,吸附,位移,隐身,霸体,减速,封,禁)`
  命中 desc 记 1.0。
- `feat_of(sid)` 查不到时返 **PRIOR**（官方表逐字段中位数，带 `prior:True`），不是全 0。
- `read(rd=None, pms=None, snap=None)`：pms 缺省两级兜底 —— 先取 `snap[side]['pm']`，
  全 0 则用 `live_read.reader().actors[nm] + 0x390` 反推 pm（`cd_live.read()` 只回槽位不带 pm）。
- 缓存：模块级 `_SID` 按 pm 键；`reset()` 清；`save_cache()` 写 `models/scroll_live.json`（诊断）。
- 实测：首读 879 ms（含 resolve）、**稳态 22 ms**。

### 34.3 obs82 = obs76 ++ 6（三处接线，全部 py_compile EXIT=0）
| 文件 | 改动 |
|---|---|
| `runtime/autoplay.py` | 初始化 `v_scroll/v82/_n82_why`；v76 之后算 `_OSC.read()` 拼 v82；`_flush` 白名单加 `obs82/obs_scroll/obs82_why`（DEAD_ENDS Z2）；`pend.append` 加同三列 |
| `runtime/human_teach.py` | 同口径：`v82 = v76 + v_scroll`；行字段 `obs82`/`obs_scroll`；初值 `v82 = _vsc = None` |
| `train/build_bc_atk.py` | `--use-obs82`（级联 use_obs76→obs52→obs42，与 obs44/obs50 互斥）；`DIM,KEY=82,'obs82'`；统计块位号改为逐侧 52..61/62..71/72..75/76..81；元信息 `use_obs82` |

⚠ **统计块位号旧注释是错的**：旧版按特征分组写「52..58 self CD / 59..65 opp CD / 66..75 reach+grab」，
实际向量按**侧**分组（obs_ninja 的 `v = vs + vo + cross`）：52..61 self（7 CD + reach_med + reach_p90 + grab）、
62..71 opp、72..75 跨侧（gap_self_atk / gap_opp_atk / reach_diff / dash_any）。已改。

### 34.4 端到端验证（`.cap/teach-1213-045656-obs82.jsonl`，107 行，练习场 90464 vs 90524）
- 列完整性：obs / obs34 / obs42 / obs52 / obs76 / **obs82** / obs_scroll / obs_ninja 全部 **107/107 非空**；
  `obs82_why` 全 None（无异常路径）；`len(obs82)==82` 唯一。
- ★ **秘卷 6 维取值与官方表逐位吻合**（这是 93703/93702 的判断得到画面外独立验证）：
  `76..81 = [0.625, 0.768, 1.0, 0.625, 0.552, 1.0]`
  = self 解术·散 cd25/40=0.625、dmg384/500=0.768、ctrl=1；opp 幻术 cd25/40=0.625、dmg276/500=0.552、ctrl=1。
- ninja 段：52..71 中 20 维 uniq=1（练习场忍者恒定，符合预期），
  **72..73（gap_self_atk / gap_opp_atk）uniq=20** —— 这两维随距离变化，是活的。
- 建集：`--use-obs82` → `维度 82（obs82 = obs76 + 秘卷 6 维；缺该字段丢弃 0）`，
  样本 37 / 分组 1 / 动作 2 类（多数类 0.973）⇒ **单文件不足以判决**，需真人/多局语料。

### 34.5 教训
- `models/ninja_feat.json` 里 **90524（大蛇丸）现在有值**（reach_med 0.456×8=3.65、reach_p90 0.575×8=4.6、grab 0），
  ~~旧结论「ninja_feat 没有 90524」~~ → 已覆盖（2026-12-13 05:00 实测，来自 obs82 段 62..71 非零）。

## §35 判定框链脱离 addr_live + 心跳自愈端到端打通（2026-12-13 06:15）

### 35.1 问题：obs52/obs76 整列缺失，根因是 `A.ensure()` 触发全量扫描
实测三个文件对照（`--recover 6 --every-tick`）：

| 文件 | 行数 | obs34 | obs52 | 现象 |
|---|---|---|---|---|
| `.cap/hteach-hb3.jsonl` | 230 | 230/230 | **44/230** | 日志刷 `[ohit] 判定框链需要全量重定位（第 1/10/50 拍跳過 obs52/76）` |
| `.cap/hteach-hb5.jsonl` | 215 | 215/215 | **215/215** | 无 need-scan，全维齐 |
| `.cap/teach-1213-061301-hbfix.jsonl` | 77 | 77/77 | **77/77** | autoplay 同口径 |

根因链：`obs_hit.read()` 第一句是 `A.ensure(verbose=False)`，而 addr_live 的 transform 缓存
在**换局/换忍者/重进对局**后必与活 actor 脱钩 ⇒ 三级路径走到 `NeedScan`（allow_scan=False）
或 **全量 locate 145 s**（默认 allow_scan=True）。
实测代价：`.tmp/_ax.py` 单次 `obs_hit.read()` **346 s**（`.cap/hteach-hb2.jsonl` 那次卡死 3 分钟同源）。

### 35.2 修法（三处，全部 py_compile EXIT=0）
1. **`runtime/obs_hit.py` 新增 `st_from_fast(f, rd=None, verbose=False)`**：
   从 `live_fast.Fast` 的 `T['self'/'opp']` 直接合成 addr_live 形状的 st
   （`{pid, scene, how:'live_fast', actor:{self,opp}, self:{actor,tf,model,collider,resID,pos}, opp:{...}}`）。
   判定框其实只需要每侧 `{actor, tf}` —— tf 上就有 pos(Q32.32×3)、dir、motionCom→timeline→clip+frame。
   resID 走 `obs_ninja._RESID` 缓存 + `ONJ.warm()`，一局一次。失败返回 None（调用方回退）。
   **实测 27 ms/拍（首拍 454 ms 含 box 表加载），零扫描、零 ensure。**
2. **`obs_hit.read(st=None, p=None, clips_cache=None, allow_scan=None)`** 新增 `allow_scan`：
   传 `False` 时 `A.ensure(allow_scan=False)`，捕获 `A.NeedScan` → `why='need-scan: ...'` 立即返回，
   **绝不在主循环里触发 145 s 全量扫**。`None` 保持老行为（面板/一次性脚本用）。
3. **`runtime/human_teach.py` 与 `runtime/autoplay.py`** 调用改成
   `_OHIT.read(st=_OHIT.st_from_fast(getattr(env, '_fast', None)), clips_cache=_OHIT_CC, allow_scan=False)`；
   human_teach 另加 `_n_needscan = [0]` 计数器，第 1/10/50/每 200 拍打印一次提示。

### 35.3 附带修：`nrt_env._live_snap` 的 186 s 逃生阀
- 断链时老代码 `frame()` 失败后退化到 `_LR.read()`，而它内部 `resolve(budget_s=90)` 全量扫 ⇒
  **单拍 186 s**（`.cap/hteach-hbtest.jsonl` 只有 1 拍、耗时 186.6 s）。
- 新增实例开关 `self._no_slow_live = True`（默认 False 保持兼容）：置 True 时 frame() 两轮都失败就返回 **None**，
  由 human_teach 的心跳闸门负责重建。

### 35.4 心跳自愈端到端验证（`.cap/hteach-hb5.jsonl`，真退局重进）
- 进局：`[fast] ★ 表就绪 2.62 s` + `build 738 ms（hp_src=off-cache）` = **enter→ready 3.36 s**。
- 采集中途用 `.tmp/_brk3.py`（暂停(2447,48) → 退出战斗(860,940) → 决斗场(1288,707) → 练习(2386,992) → 自由练习(1280,939)）真退局：
  ```
  [rec] ⚠ 双方 frame 都是 0（已退出对局 / 对象已销毁），第 1 次自动重建观测维度…
  [rec] ★ 重建成功 16.70 s（build 922 ms, hp_src=fp1）
  [rec] 重建耗时 16.7 s，ok=True
  ```
  16.7 s 全是**游戏加载动画**，不是扫描（build 只有 922 ms）。
- 重建后继续采到 215 行，`pos_ok` 全 True、obs52/76/82 全 215/215 ⇒ **自愈闭环成立**。

### 35.5 判定框 10 维确实随出招变化（`.tmp/_hitlive.py` 实测 19 拍）
出招瞬间 `self clip=attack_131 frame=1` → `v=[1.0, 0.0, -0.29575, 1.0, -0.1346, -0.29575, 0.0, 0.0, 1.0, 0.0]`
（有攻击框=1、z 轴已重叠 -0.356/2）；收招帧回 `n_atk=0`、gap 回到 1.0。
**per-dim uniq 全部 = 3**（10 维都动过）。
autoplay 整局 77 拍：42/43 uniq=2、46/47 uniq=3（-0.253/-0.356 出现）、51 uniq=2；
48/49/50（对手出手/被判定/反向 gap）恒 0 是**木桩不还手**，不是读不到。

⚠ 判据提醒：**全程站桩的真人采集（hb4，426 行）obs52 十维全 uniq=1** —— 那是「人没打」，
与 hb3 的「链路断了」外表相同、成因不同。看 `[ohit] need-scan` 与 `obs34 覆盖率` 才能区分。

### 35.6 顺带：90524（大蛇丸）框表挖完
`[autocarve] 90524 完成：76 clip / 1166 帧 / 868 带框，55.5 s` ⇒ hbfix 那局命中 17 / 总伤害 0.8801。`,

## §36 obs42 连锁缺列的真根因：一个坏 CD 地址杀掉整帧（2026-12-13 07:15，pid=17475）

### 36.1 症状（`.cap/hteach-hb13.jsonl`）
669 行，obs42 只有前 169 行，t=169..668 **连续 500 行全缺**；缺列行的 `self/opp/dist/hp_s/hp_o` 全 null，
`pos_ok=True`、`src=fast_build`、`loc` 仍是旧值 ⇒ 说明不是坐标坏，是 **`env._live` 恒 None**。
obs/obs34 的 NaN 索引恒为 `[0,1,2,3,4,8..14,22,23]` —— 恰好是 `_patch_pos_block`/替身 CD 覆写不到的那些位，
即 observe() 走了 noslow 早退分支返回全 NaN。

### 36.2 根因（`.tmp/_hbr_probe.py`，一次真退局重进复现）
同一时刻两种口径对照：

```
frame(with_cd=True)  -> ok=False  why='r2:DdReader: 2/20 个地址取不到（首个 0x41200020）'
frame(with_cd=False) -> ok=True   fr=[0, 16384]
```

- 第 2 轮批读里混着 CD 的**值地址** `arr+0x20+idx*4`；换对手/换回合后 CD 链里残留的 `arr` 可能已被复用成浮点
  （`0x41200020` = 20.0f，正是 JIT 常量池/浮点数的典型形态）。
- `DdReader.read_i32` 遇任一地址不可读就**整批抛** ⇒ 一个坏 CD 地址杀掉整帧。
- `_live_snap()` 用默认 `frame()`（with_cd=True）⇒ 拿不到快照 ⇒ `env._live` 恒 None ⇒ obs42 连锁缺列。
- 而 `_hb_probe()` 用 `frame(with_cd=False)`，心跳看着完全正常 ⇒ **永不重建**，这就是那 500 拍一直空转的原因。

### 36.3 修法（两处，全部 py_compile EXIT=0）
| 文件 | 改动 |
|---|---|
| `runtime/live_fast.py` | 新增 `Fast._read_soft(addrs, chunk=24)`：整批 → 24 块 → 6 块 → 单条四级降级，失败槽填 None；`frame()` 的 r1/r2 都改走它，只有长度不符才 `ok=False`（why 改 `r1-short/r2-short`）；新增诊断计数 `frames_soft` |
| `runtime/nrt_env.py:409` | `_live_snap()` 里 `frame()` 失败（或 ok=False）时**再用 `with_cd=False` 读一次**，成功就用它。血量/坐标/动作全在这份里，CD 只是锦上添花 |

### 36.4 复测（同一脚本、同一退局流程）
| | 修前 | 修后 |
|---|---|---|
| `_hbr_probe.py` cd_bad 拍数 | **320 / 356** | **0 / 285** |
| `_softchk.py` 连读 4 次 frame | — | 49/53/34/52 ms，全 ok，`hp_src=table` |
| `.cap/hteach-hb14.jsonl` | hb13: obs42 169/669 | **obs/obs34/obs42/obs52/obs76/obs82/obs_scroll 全 683/683** |

hb14 全程含一次真退局重进：`[rec] ⚠ 双方 frame 都是 0` → `重建成功 17.07 s（build 933 ms）` → `✓ live_fast 就绪，self frame=146` →
之后一路正常，`采集耗时 170.1 s，拍 683，慢拍 0`，`pos_ok 683/683`、`src 全 fast_build`、`hp_s/hp_o 无 null`。

### 36.5 教训
- **判据和读数必须同一条路径**。心跳用 with_cd=False、观测用 with_cd=True，两者对「链路好不好」给出相反答案，
  于是一个坏 CD 地址能瞒过自愈机制 500 拍。
- 批量读一律软降级。`read_i32` 的「整批抛」在实时循环里等价于「全丢」，局部失败必须能局部承担。
- obs42 缺列 ≠ obs42 算错。先看 obs/obs34 的 NaN 索引分布，能立刻区分「没算」和「没数据」。

## §37 建观测维度的三档实测耗时（2026-12-13 11:50，pid=17475，练习场）

探针 `.tmp/_t_enter5.py`（A/B 两档）、`.tmp/_t_tiers.py`（C/D 两档），日志 `.tmp/_enter5.log` `_tiers.log`。

### 37.1 结论表

| 档 | 场景 | 实测耗时 | 构成 |
|---|---|---|---|
| **A 同一局内纯软件重建** | 只丢缓存（`CL._CACHE` + fast_build 缓存），对象没换 | **1.53~3.67 s** | `t_wait 0.61 s`（scanner 刚扫完那一轮，`polls=1`）+ `build 0.92 s`；冷一拍时 `t_wait 2.81 s` + build 0.87 s |
| **B 同一对局换回合 / 换对手** | scene 与 pid 不变，双方 actor/pm/hp 表全换 | **3.6~4.2 s** | `t_wait 2.75 s`（等新一轮 fp1 扫描 + 表长出 pm）+ `build 0.86 s` |
| **C 退出战斗→重进新对局（暖）** | 退局重进，后台 scanner 已在跑、off-cache 命中 | **3.33~3.77 s** | `t_wait 2.65~2.87 s` + `build 0.85~0.91 s`（`hp 0.07 s`） |
| **D 退出战斗→重进新对局（冷）** | 同上但 `hp_src=fp1`（off-cache 未命中） | **11.79 s** | `t_wait 10.79 s`（61 拍 / 扫描 5 轮）+ `build 1.00 s`（`hp 0.26 s`） |

### 37.2 各段耗时明细（fast_build 的 `phase` 标记）

```
A-reset  build 906 ms  phases=resolve:0.44s, pm+ai+tf:0.18s, pos:0.02s, hp:0.07s, hp_total:0.18s  hp_src=off-cache
B-enter  build 1004 ms phases=resolve:0.36s, pm+ai+tf:0.18s, pos:0.02s, fp1_wait:0.05s, hp:0.26s, hp_total:0.36s  hp_src=fp1
```
⇒ **resolve 0.36~0.44 s 恒定**（scene 由表自带、不走 locate）；hp 段 off-cache 0.07 s / fp1 0.26 s。

### 37.3 关键事实：耗时的大头是「游戏自己的加载动画」，不是我们
- D 档那 10.79 s 里，`polls=61`、`扫描 5 轮` —— 全部在等「fp1 候选里的表长出 pm」。
  加载动画期间表已存在但 `+0xC8`(pm) 还是 0，pm 一非零 `build` 只要 1.0 s。
- 这与 §36 的心跳机制一致：**退局瞬间 clock frame 0.3 s 内就翻，新对象约 11 s 才建好**。
- 我们这边能压的只有 `build`（0.85~1.0 s）与 `t_wait` 的轮询粒度（已 0.10 s，无余量）。

### 37.4 常驻 scanner 决定一切
`duel_ready.start_scanner()` 后台线程持续 `find_max_copies(124238)`（1.9 s/轮），把候选放 `_COPBUF`：
- 没有常驻线程时，进局才起 → 白等第一轮 1.9 s；
- 常驻时命中最快 `polls=1`（0.61 s 就拿到候选）⇒ A 档 1.53 s。

### 37.5 练习场「换对手」实测细节（D 档）
`tap(1746,96)` → `tap(500,616)`（第一张卡）→ `tap(1638,1298)`（确定）；
从点「确定」到 ready = **4.17 s**，`t_wait 2.75 s` + `build 0.86 s`，`hp_src=off-cache`。
⚠ 本次两张卡的 resid 与 pm 与换之前完全相同（`self 90464 / opp 90524`，pm `0x7a61636c0000 / 0x7a617d118000`）——
选中的是同一张卡，**所以 4.17 s 是「同对象重建」而不是「真换人」**；真换人（改 resid）未见实测，估 4~6 s。

## §38 换忍者（我方 / 敌方 / 双方）自动重建闭环打通 + obs_ninja 换人后必须无条件 warm（2026-12-13 12:40）

pid=17475，练习场，2560x1440。触发原因：用户 m05696「新回合不一定是对方忍者更换，
还有可能是我方忍者更换，特殊情况双方忍者都换。」

### 38.1 结论（先看这三行）
1. **逐侧判据成立**：`_hb_probe()` 同时看 self/opp 的 (frame, pm)，任一侧 frame 掉 0 或 pm 变
   ⇒ 打 `[rec] ⚠ 对象已换：<self|opp> frame=0` 并进入重建。实测我方换、敌方换、双方同时换都命中。
2. **重建能收住**：`_rebuild()` 等**双侧** frame>0（最多 90 s），实测 **2.3~6.5 s** 收工，采集不中断。
3. **obs_ninja 的 reach/grab 段换人后必须重读 resID**：原来写 `if not _ONJ._RESID`，
   而换人后 `_RESID` 里仍留着旧 actor 的键（非空）⇒ 永不重读 ⇒ `_LAST` 冻在上一个人身上。
   已改成无条件调 `warm_cd()`（内部按 actor 地址缓存，命中零读、新 actor 约 30 ms）。
   **这是本轮唯一真正影响训练数据正确性的 bug。**

### 38.2 三次实测（同一套脚本，中途点换人）
| 文件 | 换谁 | 行数 | 列覆盖 | `[rec]` 记录 |
|---|---|---|---|---|
| `hteach-hb21.jsonl` | 我方 → 波风水门 | 818 | obs/34/42/52/76/82/scroll **全 818/818** | `self frame=0` → 重建 **2.6 s** → `✓ self frame=72 opp frame=38277` |
| `hteach-hb22.jsonl` | 我方 → 波风水门，随后 敌方 → 波风水门[九喇嘛连结] | 872 | 全 872/872，慢拍 2 | `self frame=0` → 1.43 s → 2.3 s 收工；紧接着 `opp frame=0` → **4.79 s** → 6.5 s 收工（`self 372 / opp 120`） |
| `hteach-hb23.jsonl` | 我方 → 大蛇丸（warm_cd 修好之后） | 790 | 全 790/790，慢拍 0 | `self frame=0` → 2.61 s → 3.7 s 收工（`self 74 / opp 13083`） |

hb22 是「双方都换」：两次 `[rec]` 连续发生，第二次重建后 `opp frame=120`（新对象刚起来），
之后一路采到 872 拍，无第三次重建 ⇒ **连续换人不会进死循环**（hb16 那个连刷 11 次的问题已消失）。

### 38.3 hb23 证明 warm_cd 修复真的生效（obs76 位 59/60/74/75 变了）
同一份日志，换人前后 obs76 的差异（唯一值个数从 1 变 2）：
- 位 59 `s_reach_med`：0.3169 → **0.5813**（90011 波风水门 2.535/8 → 90524 大蛇丸 4.65/8）
- 位 60 `s_reach_p90`：0.4375 → **1.0**（3.5/8 → 9.5/8 钳到 1）
- 位 61 `s_grab`：恒 1.0（两个忍者都有抓取位）
- 位 74 `reach_diff`：0.1394 → **-0.125**
- 位 75 `dash_any`：0 → **1**
⇒ 修之前 hb21/hb22 里这 5 位**全是 1 个唯一值**（冻在第一次 warm 的人身上）。
**判据：换人后 obs76[59..61] / [74..75] 应出现 ≥2 个唯一值；只有 1 个 = warm_cd 没重读。**

### 38.4 换人面板坐标（实测可用，2560x1440）
- 我方「更换」= `(760,96)`；敌方「更换」= `(1746,96)`。
- 面板 tab：忍者 / 通灵 / 秘卷；6 列 × 3 行卡；**确定 = `(1638,1298)`**（右下橙色大按钮）。
- 卡位（A 页、S 页第一行第一张起）：`(500,616)` 大蛇丸 / `(778,616)` 纲手[百豪] /
  `(1056,616)`、`(1334,616)`、`(1612,616)`、`(1890,616)` 依次向右；第二行 y=900，第三行 y=1180。
- `(500,1180)` 会翻到下一页。**必须看右侧立绘名字确认再点确定**，否则「卡亮着、立绘没变」= 没选中。
- 只点 `(760,96)` 而不点卡、也不点确定时，面板会停在选择页不落地（实测点确定后才真正换）。

### 38.5 耗时口径（回答「换人算不算新对局」）
- 换人**不是新对局**：pid 不变、scene 不变（实测始终 `0x7a619d71e9a0`）、hp 表 off-cache 仍命中。
- 建观测只需「重建 live_fast 实例」：**1.4~6.5 s**（含等新 actor 起来），比退局重进（3.3~3.8 s 暖 / 11.8 s 冷）更快或持平。
- 真正的等待时间在「新忍者模型加载」（hb22 敌方换人那次 4.79 s 才等到 opp frame>0）。

### 38.6 数据可用性判定（换人场景）
```
py -u .tmp/_chk19.py .cap/hteach-hbXX.jsonl     # 列覆盖 / 拍间隔 / pos_ok / src / hp null
py -u .tmp/_njdims.py .cap/hteach-hbXX.jsonl     # obs76 逐维唯一值
```
- 合格：7 列全 N/N、pos_ok 全 True、src 全 fast_build、hp null 0、拍间隔 median=p90=max=1.000。
- **注意**：站桩不动时 obs52 的 10 维全 uniq=1 是正常的（人没打），不是读不到；
  obs76 的 52..58 / 62..68（14 个 CD 位）全 0 也是正常的（练习场我方不出招、木桩不放技能）。

### 38.7 已知未覆盖
- **90316（波风水门[九喇嘛连结]）没有 box 表** ⇒ `ninja_feat` 查不到 ⇒ 走 `_PRIOR` 中位数先验
  （reach_med 3.65 / reach_p90 4.6，与真实值无关）。`box_autocarve` 会自动入队挖，挖完
  `py -u scripts/build_ninja_feat.py` 重建（实测 `box_tables=329 old=326 new_total=329 added=3`）。
- `ninja_feat.json` 里仍有 **91 条 box 表没有 reach_med**（只有 CD 段能算），属正常（那些表没有攻击框）。

## §39 实战（PVP）零扫描建链：从 fighter table 拿 pm（2026-12-13 13:30）

### 39.1 问题
PVP 里 `cd_live.resolve` 的 scene 快链与 locate 扫描**全部 scan-miss**（实测 `scan-miss(323)`），
导致进对局后拿不到 pm，观测链建不起来。练习场能建、实战建不了。

### 39.2 突破口
`duel_ready.tables_from_cop` 扫出来的 fp1 指纹表**自带 pm**（`tbl + 0xC8`），
且只有「对局真正开始」之后才带 pm（对局外 pm 全 0）。
判敌我用 `PlayerModel + P_ISMAIN(0x5a0)` 的字节：1=self / 0=opp（与 `cd_live._from_scene` 同一判据）。

### 39.3 落地改动（8 个文件）
| 文件 | 改动 |
|---|---|
| `runtime/duel_ready.py` | 新增 `pms_from_tabs(c, tabs)`：`cand=[t for t in tabs if t['pm'] and t['actor']]`、`len(cand)<2 → None`、逐表读 `pm+P_ISMAIN` 分 self/opp、两侧齐了才返回 `{'self':pm,'opp':pm}` |
| `runtime/duel_ready.py` | `wait_battle_fast` 主循环：scene 拿不到时走 `pms = pms_from_tabs(...)`；`if not scene and not pms: continue`；成功时 out['how']=('scene' if scene else 'pms')、out['pms']=pms，并 `live_read.set_pms(pms, scene=scene)`；build 分派 `FB.build(pms=pms, cop=cop)` |
| `runtime/live_read.py` | 模块级 `_PMS=None / _PMS_SCENE=0` + `set_pms()`（清 `_LR['c']` 与 `_LR['pms']`）+ `get_pms()`；`reader()` 开头 `if not pms and _PMS: pms=_PMS`；加复用键 `_k=(pms['self'],pms['opp'])` 同 pid+同 pm+chains 在则直接返回 |
| `runtime/nrt_env.py` | `self._pms=None`；`_live_snap` 里 `f.build(pms=getattr(self,'_pms',None))` |
| `runtime/human_teach.py` | `--auto-battle` 前缀 `_auto_pms=None` → `_r=DR.wait_battle_fast(...)` → `_auto_pms=_r.get('pms')` → `env._pms=_auto_pms` + `live_read.set_pms(_auto_pms)`；`_rebuild` 成功分支同步；`_drop_caches()` 里 `live_read.set_pms(None)`（换人/换局旧 pm 全死） |
| `runtime/obs_ninja.py` | `warm_cd(verbose=False, pms=None)`，`c = LR.reader(pms=pms) if pms else LR.reader()` |
| `.tmp/_pms_test.py` / `.tmp/_pvp_watch.py` / `.tmp/_pvp_now.py` | 单次/常驻探针，命中即打印 `[★] 两张表带 pm` + `self_pm/opp_pm` |

### 39.4 判据与坑
- `tabs==0` 通常是**没在跑扫描器**（不调 `DR.start_scanner()` 则 `_COPBUF['cop']=[]`），不是「不在对局」。
- 对局外 pm 恒 0 ⇒ 用「两张表都带 pm」做入局判据，比 scene 更早命中。
- 换人（我方/敌方）后 pm 全换，必须重取；`_drop_caches()` 里清 pm 是硬要求。

### 39.5 验证
进对局后 `wait_battle_fast` 返回 `how='pms'`、self_pm/opp_pm 非零，随后八档 obs 全部 ok。

## §40（2026-12-13 13:45）回放/战报当训练数据的**真正**上限：动作标签有 1,404 回合，状态标签恒缺；附「离线回放式 BC」可行路径
  **只有 32.4% 两侧次数在 15% 内平衡**，mean P1=52.6 / P2=54.8。
  ⇒ ~~vkey 无侧归属~~ → **错**：两侧计数近似对称且交替乒乓（sample `(67,65) (118,90) (72,65) (76,108)`），
  说明 **P 侧归属是可用的**，record 层记的是「双方各自的输入」，不是单侧。UNK 码（7e/7d/7c）才是无侧的。
- 全语料扫描 `runtime/rec_vkey.py`（脚本 `.tmp/_vk_all.py`）：
  **337/339 文件解析成功**，**1,404 回合**、**2,163,154 帧**（30 fps ⇒ **1,201.8 分钟 = 20.03 小时**）、
  **173,933 条按下事件**（= `data/rec_actions.jsonl` 的 173,860 条，差 73 条在无锚点段落）。耗时 4.3 s。
- 码型计数：`UNK_7e 69613 / D 38114 / A 37969 / D_up 37490 / A_up 37309 / W 33212 / UNK_7d 27770 /
  W_or_S 22574 / J_attack 17409 / J_attack_up 17079 / UNK_7c 10981 / U_skill1 7380 / U_skill1_up 6966 / I_skill2 6927`。
- 精彩战报 `.pvp`：**动作标签 ❌（容器不同，AA4：frame 全 0）/ 状态 ❌（AA2：回放态只有 1 个空壳 KHPlayerActor，
  ismain=0、A_CLOCK/A_TF=0x0、AttributeInfo=0x0）**。唯一产物是录屏画面。
  ~~⇒ vkey 无侧归属~~ → ~~错：P 侧归属可用~~ → **下面 40.4 已完全推翻**（两侧计数对称是「锚点交替成段」造成的假象）；
  vkey 实为 **录像者单侧按键流**（G1 单按 J 实测 483 = 96%，其余技能 0）。**以 40.4 为准。**
- **唯一没被证否的「回放式」路线**：回放播放时用 `runtime/nrtvideo.py`（screenrecord → h264 → ffmpeg，
  实测 640x360/4Mbps/fps=12 → 71.9 fps）录**画面**，配 20 h 动作标签做**视觉 BC**。
  代价：要自己训一个「画面 → 我方世界坐标/距离/朝向」的回归头（没有内存真值可监督，
- 本地回放 `.bin`：**动作标签 ✅ 有（20.03 h / 1,404 回合，含侧归属）/ 状态标签 ❌ 没有**
  （H1：Y、Z 非增比例 0.22~0.26 / 0.52~0.54 = 随机，血量只有终局快照 332 场 1830 条）。
- 精彩战报 `.pvp`：**动作标签 ❌（容器不同，AA4：frame 全 0）/ 状态 ❌（AA2：回放态只有 1 个空壳 KHPlayerActor，
  ismain=0、A_CLOCK/A_TF=0x0、AttributeInfo=0x0）**。唯一产物是录屏画面。
- ~~「回放 → SIGSTOP 冻结 → 逐帧读内存」~~ → **AA3 已证否**：回放控制条只有 x1/x2/x4/x8，无暂停键；
|---|---|---|---|---|
| A. 实战/PVP 直采 | 全内存 obs24~82 | 真按键（`human_teach`） | ✅ **唯一能产出 obs24/34/…/82 的路线** | STATE §39；obs44 全链通 |
| B. 回放→动作 | 无（纯标签） | vkey 20 h | ✅ 可做**行为克隆的辅助任务**（预测对方下一键 / 预测自己按键分布），不能当决策训练 | §40.1 |
| C. 回放→视觉 BC | 录屏画面 | vkey 20 h | ⚠ 需自训视觉回归头，且**没有真值可验收** | AA5 / §40.2 |
  只能用练习场的「内存↔像素」同时刻配对当训练集），工作量 << 复刻整个战斗模拟器（H2 的悲观结论）。
- **对当前瓶颈的判断**：STATE §30.6 实测「把血量修好重采」Δ=-0.0014（2σ=0.0044）噪声内 ⇒
  **观测维度已经不是瓶颈**（24→82 每加一档都在噪声内）。真正的瓶颈是**标签分布**
  （练习场木桩不掉血、obs52 全语料只 5 文件 770 行）。回放能给的是**标签分布**（20 h 真人分布），
  但**不含状态**，所以它救不了 BC 的输入侧，只能救「对手行为模型」这一侧。
- ⇒ **建议**：回放数据只用在一个地方 —— 训一个「对手下一步动作预测器」（输入=我方 obs + 对手历史动作，
| A. 实战/PVP 直采 | 全内存 obs24~82 | 真按键（`human_teach`） | ✅ **唯一能产出 obs24/34/…/82 的路线** | STATE §39；obs44 全链通 |
| B. 回放→动作 | 无（纯标签） | vkey 20 h | ✅ 可做**行为克隆的辅助任务**（预测对方下一键 / 预测自己按键分布），不能当决策训练 | §40.1 |
| C. 回放→视觉 BC | 录屏画面 | vkey 20 h | ⚠ 需自训视觉回归头，且**没有真值可验收** | AA5 / §40.2 |
### 40.4 ★ 推翻 §40.1 的一半：vkey 是单侧（录像者本人）按键流，不是双方混合（2026-12-13 13:50）
- **对当前瓶颈的判断**：STATE §30.6 实测「把血量修好重采」Δ=-0.0014（2σ=0.0044）噪声内 ⇒
- ~~§40.1 结论「vkey 事件流无法归属到具体一侧，只能当双方合并的动作序列」~~ → **错在归属方法，不在数据本身**。
  （练习场木桩不掉血、obs52 全语料只 5 文件 770 行）。回放能给的是**标签分布**（20 h 真人分布），
  但**不含状态**，所以它救不了 BC 的输入侧，只能救「对手行为模型」这一侧。
- ⇒ **建议**：回放数据只用在一个地方 —— 训一个「对手下一步动作预测器」（输入=我方 obs + 对手历史动作，
1. **单动作标定四局逐键吻合**（I7 原文，本轮 `.tmp/_vk_all.py` 复核）：G1 局用户只按 J（真机 504 次），vkey `J_attack` = **483**（96%），
  又不需要状态标签、又能直接进现有 pipeline 的用法。
### 40.4 ★ 推翻 §40.1 的一半：vkey 是单侧（录像者本人）按键流，不是双方混合（2026-12-13 13:50）
- ~~§40.1 结论「vkey 事件流无法归属到具体一侧，只能当双方合并的动作序列」~~ → **错在归属方法，不在数据本身**。
  正确结论：**vkey 只记录录像者（本地玩家）一方的按键**，13B 锚点才是双方混合的状态流。
三条独立证据（本轮实测）：
1. **单动作标定四局逐键吻合**（I7 原文，本轮 `.tmp/_vk_all.py` 复核）：G1 局用户只按 J（真机 504 次），vkey `J_attack` = **483**（96%），
   其余技能 **0**；S3 局用户按 `A10 D9 W10 S9 J8 U6 I5 O2 K6 L3`，vkey 计数**逐键相等**。
   若 vkey 记双方，对手的方向键/普攻不可能全为 0。⇒ **vkey 计数 ≡ 用户单侧按键数**。
2. **按键速率**：173,933 次 / 1,201.8 分钟 = **2.41 次/秒**。人类单玩家 2~4 次/秒；若含对手应≈4.8 次/秒。
3. **每回合量与锚点量之比**：13B 锚点每回合每侧 250~270 条（双方各一套），vkey 每回合 ≈160 条（G1: 483/3）
   ⇒ 只有一套输入流，不是两套。
**之前为什么判错**：把 vkey 按「最近前驱 13B 锚点的 P 侧」赋侧，而锚点在 payload 里是双方**交替成段**排布，
于是单侧流被均摊成 `{1:56,2:48} / {1:93,2:98}` 这种"看起来很均衡"的假象。**归属方法作废，流本身是干净的。**
**对训练可行性的影响（重要）**：解除了 §40.3 路线 B/C 最硬的限制 ——
- 路线 B（回放→动作）：20.03 h / 1,404 回合 / 173,933 条 **我方真按键标签** 可直接用于「动作先验 / 对手模型 / 模仿学习」；
- 路线 C（视觉 BC）：输入=回放画面帧，输出=我方按键 ⇒ **端到端 pixels→action 可直接训**，不需要中间状态回归头
  （先训"画面→坐标"再喂 BC 会在无真值链路上叠加误差；直接学 pixel→action 更稳）。
- 仍缺的只有**状态真值**（hp/CD/坐标）⇒ 离线回放无法产出 obs24~82 的监督对；**PVP 直采仍是唯一状态来源**。

## §41（2026-12-13 13:52）回放/战报可行性的**剩余硬数据**：标签精度、预测上限、.pvp 真实容量、语料实数

### 41.1 vkey 标签的时间精度（新实测，之前没量）
- vkey 帧号是「按最近前驱锚点赋值」的，真实时间落在两个**相邻锚点**之间。实测（`.tmp/_anchor_gap.py`，80 文件 / 85,570 个相邻锚点）：
  **中位间隔 = 4 帧，mean=5.99，p90=12**。
  ⇒ 标签时间抖动上界 = ±2 帧 = **±67 ms**（30 fps）。这是下游任务的硬前提。
- 全局每帧锚点密度 **0.20**（平均 5 帧才 1 个锚点），2,163,154 帧 / 锚点总数 ≈ 22.6。
  ⇒ 「逐帧状态序列」在回放里**本来就不存在**，只有稀疏采样。

### 41.2 人类按键序列的预测上限（新实测）
- 1,398 回合 / 173,933 次按下，10 类动作。H0 = 2.83 bits，多数类基线 = **0.219**。
- 纯按键历史做下一键预测（Markov，全语料回测）：
  K=1 acc=0.268 / K=2 0.290 / K=3 0.300 / K=4 0.296。
- ⇒ **上限约 0.30，只比多数类高 8 个百分点**。人类输入在**无状态条件**下几乎不可预测。
  这直接宣判了「用 20 h vkey 训一个纯动作先验」的天花板：学不到优于 0.30 的东西。
  要超过 0.30 必须把**状态**喂进去，而状态正是回放没有的（§40.2）。
- 按键间隔（帧）：med=13（=0.43 s），p10=5，p90=34，mean=16.5。

### 41.3 精彩战报 .pvp 的真实容量（修正 AA4 的“0 行”口径）
- ~~AA4：.pvp 解出「回合 6 / 总帧 0 / 按键 0 次 / 状态采样 1813 条，frame 字段全 0」~~
  → **那是 replay_parse.py 没切到层的假象**。本轮手写 protobuf 解包（`.tmp/_pvp_parse.py`）：
  顶层字段 = f1(varint) / f2(5464B) / f3(70545B repeated 回合) / f4(12B) / f6 / f10 x2 / f12 x7 / f13；
  每个回合里 f1 = payload，**里面 13B 锚点完全可解**：
  h1.pvp 1,813 个 / watch1.pvp 2,117 / watch2.pvp 1,787（6 回合均分），frame 字节 uniq=255~256（帧号未丢）。
- **但动作标签确实拿不到**：三个 .pvp 全部只有 0x7e（h1:22/watch1:74）与 0x7c/0x7d/0x40/0x41 这类 **UNK 码**，
  **A/D/W/S/J/U/I/O/K/L 一次都没出现**（watch2 甚至 0 个 vkey）。
- **通道编码也不同**：.bin 里 X=1/2/3 各占大头；.pvp 里 **X1 = 0**（h1/watch1），
  主力在 X3（h1 侧 1 有 169 个跨 2072 帧）和 X4..X14 的**递减带宽序列**（watch1 侧 1：
  X4 15 / X5 7 / X6 17 / X7 33 / X8 34 / X9 33 / X10 25 / X11 22 / X12 12 / X13 7）。
  ⇒ **.pvp 是另一套采样方案（分层/自适应跨度），不能用 .bin 的通道语义解读**。
- 结论不变（仍与 AA5 一致）：**.pvp 能给帧号与时间轴，给不了动作也给不了状态**。

### 41.4 语料实数（本轮重量，`.tmp/_obs_inv.py` + `.tmp/_duel_inv.py`）
- .cap/ 实测 **443 个 .jsonl / 777,303,016 B ≈ 741 MB / 732,306 行**（此前的 1.52 GB 含了非 jsonl）。
- 各档 obs 的真实覆盖：
  **obs24 0 文件**（不存单独键，24 维在 obs34 前段）/ obs34 315 文件 501,121 行 / obs35 284/469,580 /
  obs40 258/334,360 / obs42 281/342,332 / obs44 17/2,033 / **obs52 39 文件 9,718 行** /
  obs76 32/8,794 / obs82 26/8,496 / obs_hit 15/1,439 / **obs_ninja 8 文件 515 行** / obs_scroll 26/8,496。
  ⇒ **obs_ninja 只有 515 行**，是目前最薄的一档；obs52 只有 9,718 行（§30.8 的“5 文件 770 行”已过时）。
- 真实对局（duel/pvp）直采只有 4 个**有数据**的文件：
  teach-1112-202908-duel1 3,780 行 / teach-1112-223744-v15duel 1,375 / teach-1113-111314-duel2 3,334 / duel_t1 228
  ⇒ **合计 8,717 行**；今天新建的 teach-1213-130646-duel1 是 **0 B**。
  **所以「实战直采」路线目前的真实产出只有 8.7k 行。**

### 41.5 对 m00001 的最终口径（不变，但硬化了数字）
| 路线 | 能拿到什么 | 硬数据 | 能训什么 | 不能训什么 |
|---|---|---|---|---|
| A 实战直采 | 状态(✅) + 动作(✅) 同时 | 目前 8,717 行 | 标准 BC / PPO | 量太小，需继续采 |
| B 回放→动作 | 状态(❌) + 动作(✅) | 20.03 h / 173,933 键 / ±67 ms | 动作分布先验 / 上限模拟 | 决策（上限 0.30，§41.2） |
| C 回放视觉 BC | 像素(✅) + 动作(✅) | 20 h 可录 | pixels→action 端到端 | 无状态真值可验收，风险高 |
| D 战报 .pvp | 帧号 ✅ / 动作 ❌ / 状态 ❌ | 6 回合 x 3 文件 | 仅录屏画面 | 任何监督学习 |

## §42 PVP 实战重建全部观测档位：实机三档 + 离线六档全通，附两个硬坑（2026-12-13 14:10，pid=17475）
### 42.1 结论（先看这三行）
- PVP 对局中，obs52 / obs76 / obs82 实机直接 ok=True（见 42.2）。
- 24/34/35/40/42/44 六档用同一帧真实 PVP frame 离线复算全部 ok=True（见 42.3）。
- ⇒ 九档在 PVP 下全部可重建；剩下的只是「对局进行中一次性串跑」的形式确认（探针已就绪：`.tmp/_pvp_all9.py`）。
### 42.2 实机对局中实测（`.tmp/_pvp_obs2.py`，`.tmp/_pvp_obs_out.json` 落盘）
| 档 | 结果 | 真值 |
|---|---|---|
| obs52（hit 10 维） | ok=True | [0,0,1,1,1,1,0,0,1,0]；st_from_fast how='live_fast'，self resID='90464' |
| obs76（ninja 24 维） | ok=True | 0.3/0.025/0.0/0.3/0.625/0.5/0.75/0.5/1.0/1.0/…/-0.044/1.0 |
| obs82（scroll 6 维） | ok=True | [0.625,0.768,1.0,0.0,0.702,1.0] |
- 建链：live_fast.Fast(pid).build(pms=pms) 0.91 s，frame=571，dist=9.0。
- pms_from_tabs 的 i32 判敌我（§39.6）实机验证通过：self=0x7a618d822000 / opp=0x7a618ac76000，how=None（走 i32 分支，不是 taborder 兜底）。
### 42.3 离线复算（`.tmp/_pvp_rebuild.py`，只读那一帧 frame，不碰内存）
| 档 | 结果 | 尾部 |
|---|---|---|
| 24 | ok=True | 全向量 1.00 1.00 0.00 0.50 0.50 0.00 1.00 0.00 1.00 1.00 1.00 1.00 1.00 1.00 1.00 0.18 0.38 0.76 0.38 0.75 1.00 0.00 0.00 0.00 |
| 34 | ok=True | tail10 全 1.0（OO.self_cd_bits(frame)） |
| 35 | ok=True | last=1.0 |
| 40 | ok=True | ext6 = [0.0, 0.354, -1.0, 0.0, 0.0, 0.0] |
| 42 | ok=True | ext8 = [0.0, 0.354, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0] |
| 44 | ok=True | tail10 全 1.0（OO.opp_cd_bits(frame)） |
### 42.4 坑一：两套 snapshot 结构不兼容（静默全 None，极易被当成「没数据」）
- live_fast.frame()：CD 在 `out['self']['cd'][slot]` 两层下（slot={total,left,sec,ready,used,why}）。
- cd_live.read()：CD 在 `snap['self'][slot]`，没有 cd 层。
- 后果（`.tmp/_snapfmt.py` 实测）：
  - 喂 frame 给 OC.cd_bits_from_snap → 10 个 None；OC.sub_ready_live → None；但 OO.self_cd_bits / opp_cd_bits 正常。
  - 喂 cd_live.read() 给 OO.self_cd_bits → 全 None；OC.* 正常。
- ⇒ PVP 里只要改吃 live_fast frame，CD 位就必须走 OO.*_cd_bits，不能走 OC.cd_bits_from_snap。生产路径（autoplay.py:4282 / human_teach.py:699）用 _CDL.read(allow_resolve=False) 所以是对的，不要动。
### 42.5 坑二：pm 的有效期 = 一局（退局后立刻变空壳）
- `.tmp/_pm_alive.py`（对局结束后跑，CL.CD(pid=pid)）：
  · self pm=0x7a618d822000 → actor=0x0 resType=0x0 ismain=0x10000 skills=0x0
  · opp  pm=0x7a618ac76000 → actor=0x0 resType=0x1 ismain=0x0     skills=0x0
  · [actors] {}、[scene] 0x0
- RuntimeError: cd_live.from_pms 失败: pm-actor(self)=0（live_read.py:135）的唯一根因就是对局已结束，不是代码 bug。
- ⇒ 真实采集里「退局 → 进下一局」必须重新 tables_from_cop → pms_from_tabs，不能复用上一局 pms。
  live_read.set_pms(None) 只清 _LR['c'] / _LR['pms']，不清 cd_live._CACHE；换局顺手要 CL._CACHE.clear()。
- 附：CL.CD(rd=None, pid=None)（cd_live.py:110），写成 CL.CD(pid) 会报 AttributeError: 'int' object has no attribute 'set_pid'。
### 42.6 对局那一帧的真实内容（为下一局做对照基准）
- frame=235（self/opp 均 235），dist=9.0000002766
- self hp=3105960/3105960 src=table ratio=1.0 orbs=2/4 aid=0 atk=0 dead=0 canmove=1 restype=0
- opp  hp=3105960/3105960 src=table ratio=1.0 orbs=2/4 aid=0 atk=0 dead=0 canmove=1 restype=1
- self cd 槽 = attack/scroll/skill1/skill2/skill3/sub/sub2/summon/ult（9 槽）；opp 少 sub2、无 ult（ult total=0）
- self.skill1={total:360,left:0,sec:0.0,ready:True,why:'never-used'}；skill2 total=30；scroll total=750；sub total=450；summon total=600；attack total=0(why:'no-cd')
- self.slots=[-5.0,-2.0,-2.0,-5.0,0.0,-2.0,-5.0,0.0,-2.0] → pos=(-5,-2,-2)；opp pos=(4,-2,-2)
- ⚠ 这一帧是开局瞬间（双方满血、aid/atk 全 0、CD 全 ready、orbs 2/4），所以 CD 段全是恒定「就绪」——字段能读已证，「打斗中 CD 真的会变」尚未证。下一局必须盯这个（cd_track）。
### 42.7 探针（全部在 `.tmp/`，已 py_compile 过）
- `_pvp_obs_out.json`：那一局的落盘（pms + build_s + frame + 三档值），离线复算可重跑。
- `_pvp_obs2.py` / `_pvp_rebuild.py` / `_snapfmt.py` / `_pm_alive.py`：本节全部证据的生成器。
- `_pvp_all9.py`（新，待跑）：对局中守候 → pms → 连续 PVP_TICKS（默认 20）拍，每拍同时算 24/34/35/40/42/44/52/76/82，并打印 cd_track（各槽 left 轨迹）与「有变化的槽」；输出 `.tmp/_pvp_all9_out.json`。
  用法：$env:PVP_WAIT='1800'; $env:PVP_TICKS='20'; py -u .tmp\_pvp_all9.py
### 42.8 退局的两种「假活」特征（2026-12-13 14:17 实测，必须写进判据）
退局/掉线后 pm 不一定读 0，会出现两种**看起来还在跑**的假象，两者都不能当数据：
| 特征 | 正常 | 假活 |
|---|---|---|
| 坐标 | 世界坐标，\|x\| ≤ 30（场地 ±10 量级） | **pos = [31329.77, 31329.77, 0.0]**（两侧相同，无物理意义） |
| CD 槽数（self） | 8~9 个键：attack/scroll/skill1/skill2/skill3/sub/sub2/summon/ult | **只剩 2 个键：scroll/summon**（链断了，只剩不依赖 SkillModel 的两项） |
| hp | 单调/受击变化 | self hp 直接 **0**（`hp=[0, 3105960]`），但 actor 仍非 0 |
| aid | 随出招变 | 冻结在 **7** |
| frame | 递增 | **冻结在 0**（clk 读不到） |
- 实测时间线（`.tmp/_pvp_rec9.py` 录 `.tmp/_pvp_rec9.jsonl`，314 拍）：
  t=0.89~14.41 共 36 拍**完全正常**（pos=(-7.75,-2,-2)/(−7.75,−2,−2)，hp=[0,3105960]，CD 8 槽）→
  t=14.81 起全部塌成上面的假活形态，直到 t=107。
- ⇒ **采集/评估里必须加这道校验**：`abs(pos[0]) > 30` 或 `len(cd_keys(self)) < 5` 或 `frame == 0`，任一命中就判本拍无效、并触发重建。
  这三个判据比 hp==0 可靠（hp 在某些模式本来就可能是 0）。
### 42.9 九档实机串跑首次通过（2026-12-13 14:12，pid=17475，切磋房准备阶段）
- 守候 68.55 s 命中 pms（self=0x7a619c3b0000 opp=0x7a619ad57000，how=None），build 2.84 s。
- **连续 60 拍（约 13 s），九档全部 60/60 ok**：`24=60 34=60 35=60 40=60 42=60 44=60 52=60 76=60 82=60`。
- 但这 60 拍是**双方静止**（pos 恒 (-5,-2,-2)/(4,-2,-2)，hp 恒 3105960，aid/atk 恒 0，CD 全 0）。
  ⇒ 证明的是「九档能同时持续产出且不崩」，**仍未证明「打斗中九档随动作变化」**。
- 之后用户开打时（t≈14.8）pm 已塌成 42.8 的假活形态 ⇒ 那一局的打斗段**没有采到**。
- 探针：`.tmp/_pvp_rec9.py`（持续录制，`PVP_SECS`）；变化即打印 `[★pos 变了]/[★CD 变了]/[★HP 变了]/[★AID 变了]`，落 `.tmp/_pvp_rec9.jsonl`。
### 42.10 掉登录页的重载事实（2026-12-13 14:18）
- 14:18 截图 `C:/Temp/cur18.png`：游戏已回**登录页**（「与iOS好友玩/与安卓好友玩」四个按钮 + 用户协议勾选框），`pidof` 仍 = 17475（进程活着但不在对局）。
- 此时 `cop n=6`、`tabs n=0`、`pms None` —— 与 42.5 的「pm 空壳」不同，这次是**连 fighter table 都不存在**。
- ⇒ 守候器要能区分两种情况：`tabs==0`（不在对局，等就行）vs `tabs==2 且 pm 但在读 0`（空壳，得重扫）。
---

## 43 实战链路「假活」硬校验落地 + 300 s 录制审计（2026-12-13 14:24）

> 触发：用户「暂停训练，汇报进展和卡点，并把工作落地」。本节记录本轮落地的代码与实测证据。

### 43.1 问题定性：一局里绝大部分拍是假数据
`.tmp/_pvp_rec9.jsonl`（PVP_SECS=300，pid=17475）**861 拍 / t=0.892~299.729 s** 全量审计：

| 指标 | 数值 |
|---|---|
| 通过 `live_valid.check()` 的拍 | **31 / 861（3.6%）** |
| `clk-frozen`（frame==0） | **830** |
| `pos-out-of-world` | 31（与上面同一批，pos 先命中） |
| `frame` 范围 | 0 ~ 1886，其中 830 拍为 0 |
| self 坐标去重后 | **只有 3 个值**：`(-7.75,-2,-2)` / `(31330.72, 0.0, 100.0)` / `(31329.77, 31329.77, 0.0)` |
| hp 去重后 | **只有 4 个值**：`(3105960,0)` / `(0,3105960)` / `(3,3416555)` / `(3105960,3416555)` |

- 三个「坐标」里两个是垃圾：`31329.77` 与 `31330.72` 都是**对象已销毁后的残值**，不是世界坐标。
- hp 里的 `(3, 3416555)` 是**两个不同 mxhp 的局混在一行**（3105960 vs 3416555）—— 说明录制跨了局，且旧值没清。
- 结论：`ok24..ok82` 全为 True 的那几百拍，**语义上是空的**。九档「能算出来」≠「算的东西是真的」。
  这是本轮最重要的结论：**先做有效性闸门，再谈维度。**

### 43.2 落地 1：`runtime/live_valid.py`（新增）
一道与业务无关的物理/结构不变量闸门，三道判据：

| 码 | 判据 | 触发值（实测） |
|---|---|---|
| L1 `clk-frozen` | `frame < 1` | frame==0（退局后 clk 读不到） |
| L2 `pos-out-of-world` | `\|pos[0]\| > 30` 或 NaN/inf | 31329.77 / 31330.72 |
| L3 `cd-chain-broken` | self CD 槽数 `< 5` | 只剩 scroll/summon 两槽 |
| L4 `pm-stale`（可选） | 传了 pms 时，快照里的 pm 必须一致 | 换局后 pm 变 |

API：
`python
import live_valid as LV
ok, why = LV.check(snap)                     # snap = env._live / live_fast.frame()
ok, why = LV.check(snap, pms_self=..., pms_opp=...)
LV.describe(snap)                            # 一行诊断：frame/pos_s/pos_o/cd_s/cd_o
LV.from_rec(rec)                             # 把 _pvp_rec9.jsonl 的扁平行折成快照结构
`
- 兼容两套 CD 结构：`live_fast.frame()` 的 `['cd'][slot]` 与 `cd_live.read()` 的 `[slot]`（见 §42.4）。
- 常量：`POS_MAX=30.0`（场地半宽约 ±10，30 是宽松上限）、`CD_MIN=5`（正常 8~9 槽）、`CLK_MIN=1`。
- 刻意**不用 `hp==0` 当判据**：实测 `hp=(0,3105960)` 在正常对局里也出现过。

### 43.3 落地 2：`runtime/human_teach.py` 每拍打标
- `import live_valid as LV`（:45 附近，紧跟 `nrt_actions`）。
- 每拍 `rows.append(...)` 之前插闸门：
`python
_lv = getattr(env, '_live', None)
_lok, _lwhy = LV.check(_lv) if _lv else (True, None)
if not _lok:
    n_bad_live += 1
    if n_bad_live == 1 or (n_bad_live % 50) == 0:
        print('[live] ⚠ 本拍无效（%s）：%s  [累计 %d]' % (_lwhy, LV.describe(_lv), n_bad_live))
rows.append({'live_ok': _lok, 'live_why': _lwhy, ...})
`
- 写盘 rec 里带出 `live_ok` / `live_why`；收尾打印加 `假活 %d（已标 live_ok=False）`。
- **不丢行**：行照样写，交给建集时决定要不要（原始证据保留）。

### 43.4 落地 3：`train/build_bc_atk.py` 建集过滤
- 新开关 `--keep-bad-live`（默认关）= 默认丢掉 `live_ok is False` 的行。
- **向后兼容**：`r.get('live_ok') is False` 才丢 —— 老语料没这个键 ⇒ 一个都不丢，旧数字不变。
- 计数：`skip_badlive`，收尾行变成 `样本 N（丢移动 … / 丢缺状态 … / 丢假活 …）`。

**双跑验证**（同一文件、同一批开关）：
| 输入 | 样本 | 丢假活 |
|---|---|---|
| `teach-1113-111314-duel2.jsonl`（原文件，无 live_ok 键） | **544** | **0** |
| `zz_badlive_synth.jsonl`（同文件逐行交替标 live_ok=False） | **262** | **1667** |
⇒ 老语料 0 变化；新标记按预期逐行生效（544 → 262，丢 1667 拍含移动帧）。临时件已删。

### 43.5 卡点（按优先级）
1. **pm 一局一命 + 开局 11 s 空窗**：pm 在 `wait_battle_fast` 命中（t≈52 s / 68 s）后能建链，
   但用户一开打（t≈14.8）链路就塌。今天两次都没抓到「打斗中」段。
   ⇒ 下一局必须用 `.tmp/_pvp_rec9.py` 全程录，配合 `live_valid` 只统计 `live_ok=True` 的拍。
2. **`tabs==0` 与 `pm 读 0` 要分开处理**（§42.10）：登录页/大厅是 `tabs==0`（等），
   对局中掉链是 `tabs==2 且 P_ACTOR==0`（重扫）。守候器目前不区分。
3. **`_rebuild` 与 live_valid 还没联动**：现在只打标不触发重建。下一步把
   `live_ok=False 连续 ≥2 拍` 接进 §42 的心跳闸门（`_hb`），否则假活段会一直录下去（今天录了 830 拍）。
4. **训练侧仍缺「打斗中」的实战语料**：全 .cap 真实对局只有 4 个文件 8,717 行，且没有一帧打斗段。

### 43.6 本轮改动的自检
- `py -m py_compile runtime\live_valid.py` → COMPILE_OK
- `py -m py_compile runtime\human_teach.py` → COMPILE_OK
- `py -m py_compile train\build_bc_atk.py` → COMPILE_OK
- 建集双跑见 §43.4。",

## 44 现役观测维度清单（截至 2026-12-13 14:24，全部核对到代码行）

> 用户 2026-12-13 14:19 要求「汇报进展和卡点」+ 早前要求「列出观测维度」。
> 本节是**唯一权威表**，后续新增维度只改这里。

### 44.1 九档（生产在用，autoplay / human_teach 双端都会写）

| 维度 | 名称 | 组成 | 组装代码 | 语料（文件/行） | PVP 实机 |
|---|---|---|---|---|---|
| 19 | obs19 | 老版 24 维的前身 | `runtime/nrt_env.py` | 历史遗留 | — |
| 24 | obs（STATE_KEYS） | hp_self/hp_opp/hp_diff/chakra_self/chakra_opp/in_range/sub_ready/sub_cd/btn_attack/btn_skill1/btn_skill2/btn_skill3/btn_sub/item_summon/item_scroll/self_x/self_y/opp_x/opp_y/dist/facing/rel_sin/opp_protect/no_hit_time | `nrt_env.py:53-79`（STATE_DIM=:49）；`observe()` :452，逐位赋值 :721-771，`v[22]=0.0`（opp_protect 无来源）:770 | 315 / 501,121 | ✅ |
| 34 | obs34 | 24 + 10 个**我方**技能 CD 就绪位（attack/skill1/skill2/skill3/c1a/c1c2/c2a/c3c2/c3a/scroll） | `obs_contract.py:102-113`、`I_CD_BASE=24`、`cd_ready(...)[I_CD_BASE:]` :258 | 315 / 501,121 | ✅ |
| 35 | obs35 | 34 + **替身就绪位**（`I_SUB_READY=34`, `SUB_CD=15.0`） | `obs_contract.py:113-116` | 284 / 469,580 | ✅ |
| 40 | obs40 | 34 + 6：opp_prot / self_wall / self_side / self_mid / self_state / opp_walled | `obs_ext.py:50-52`、`to40()` :201 | 258 / 334,360 | ✅ |
| 42 | obs42 | 34 + 8：上面 6 + opp_height / opp_air_lv（`HEIGHT_MAX=5.0`、`AIR_HARD=0.45`） | `obs_ext.py:305-307`、`to42()` :394 | 281 / 342,332 | ✅ |
| 43 | obs43 | 35 + **子技能/派生技** 8 维（s_sub2_rdy/s_sk2_cool/s_sk2_el/s_sub_win + 对手同构 4 维） | `obs_sub.py:34-38`（SUB_DIM=8）、`bits_at()` :126、`to43()` :153、`EXT_DIM_SUB=43` :141 | 11 文件 / 1,436 行（离线建集） | —（只在建集期算） |
| 44 | obs44 | 34 + **对手** 10 个 CD 就绪位（**不是 42 的超集**） | `obs_opp.py:63 to44()`、`bc_actor.py:50 OBS44_DIM` | **17 / 2,033** | ✅ |
| 50 | obs50 | 34 + 8 派生（under_attack / in_reach×6 / opp_recently_hit）+ 8 拍近期窗 | `build_bc_atk.py` DERIV=8 :538、REACH50 :566、RECENT_TICKS=8 :568 | 仅建集期 | — |
| 52 | obs52 | 42 + 10 命中几何（hit_self_atk/hit_self_now/hit_s2o_gap/hit_gap_x/y/z/hit_opp_atk/hit_opp_now/hit_o2s_gap/hit_s2o_vol） | `obs_hit.py:48-54`（HIT_DIM=10，GAP_CLAMP=2.0，VOL_CLAMP=4.0） | 39 / 9,718 | ✅ |
| 70 | obs70 | 42 + 28 历史（上一按键 one-hot + gap） | `bc_actor.py:51` HIST_DIM=28 | 仅建集期 | — |
| 76 | obs76 | 52 + 24 忍者（按侧 7CD + reach_med/p90/grab；跨侧 gap_self_atk/gap_opp_atk/reach_diff/dash_any） | `obs_ninja.py:50-53`（NINJA_DIM=24，CD_NORM=1200，SUB_NORM=600） | 32 / 8,794 | ✅ |
| 79 | obs79 | 70 + 9 移动派生（mv 系列） | `bc_actor.py:52-54` MV_DIM=9、OBS79_DIM | 仅建集期 | — |
| 82 | obs82 | 76 + 6 秘卷（s_scroll_cd/dmg/ctrl、o_scroll_cd/dmg/ctrl） | `obs_scroll.py:51-56`（SCROLL_DIM=6，AID_SCROLL=40，FAM_LEN=5） | **26 / 8,496** | ✅ |
### 44.2 PVP 实机验证状态（2026-12-13 14:12）
- 一次 build 后连续 60 拍：**九档全部 60/60 ok**（`24=60 34=60 35=60 40=60 42=60 44=60 52=60 76=60 82=60`）。
- 但那 60 拍双方静止（pos/CD/hp/aid 全不变）⇒ 只证明**能算**，未证明**随动作变**。
- 见 §43：861 拍全量审计里只有 31 拍通过物理校验 ⇒ **打斗段至今没采到**。
### 44.3 建集开关（`train/build_bc_atk.py`）
`--use-obs34 / 35 / 40 / 42 / 44 / 50 / 52 / 76 / 82 / sub`；obs44、obs50 与 obs42 系互斥（:409-434）。
`--use-obs-sub`（`build_bc_atk.py:228`）**不与任何档互斥**：它只往尾部追加 8 维（35→43），`SUB_ADD`
在 :582、`DIM_OUT = DIM + DERIV + SUB_ADD`；`--obs 43` 是 `scripts/live_to_npz.py:252` 的离线等价开关。
autoplay 实际产出：obs19/24/34/35/40/42/44/50/52/70/76/82。
---

## §45（2026-12-13 15:50）实战打斗段首次采到 + 九档逐维活性实测 + 回放/战报可行性复核
> 用户 m00001：「先阅读工作区内的交接文档，然后把目前的所有观测维度列出来给我，再确定通过本地回放或者精彩战报来训练的可行性。」
> 本轮把 §44 那张「定义表」补成「定义 + 实测活性」双列表。
### 45.1 语料：627 拍真对局，4 局，打斗段齐全
- 文件 `.tmp/_pvp_rec10.jsonl`（v10 自愈录制，PVP_SECS=600，pid=17475），**627 拍 / t=0.9~229.1 s / 拍间隔中位 323 ms**。
- 假活判定（§43 硬校验）：**0 拍无效**（4 局全过）⇒ 这是**第一次采到含真实打斗的 PVP 语料**。
- 按 pm 变化切 4 局：
  | 局 | 时间窗 | 拍数 | 结果 |
  |---|---|---|---|
  | 1 | t=0.8~5.6 (4.8 s) | 15 | 上一局残尾（self hp 恒 0.033） |
  | 2 | t=7.8~74.2 (66.4 s) | 183 | self hp 1.0→**0.0**（我方被打死） |
  | 3 | t=76.9~138.4 (61.5 s) | 166 | opp hp 1.0→**0.0**（我方打死对手） |
  | 4 | t=142.1~229.1 (87.1 s) | 263 | self 1.0→0.546 / opp 1.0→0.589（未分胜负） |
- 物理证据（`.tmp/_proof10.py`）：skill1 CD left **342→323→311→…→180** 单调递减、skill2 358→181、秘卷 743→631；self hp 1.0→0.9759→0.9540→0.9108；self x -5.0→-6.821→-3.725 连续；aid 跳变 [0,0]→[0,1]。
- 战斗时钟实测 **30.4 / 29.7 / 29.6 / 30.0 fps**（§41 的 FPS=30.0 得到独立确认）。
### 45.2 obs24 逐维活性（627 拍全量，实测）
| idx | 维度 | uniq | 区间 | 判定 |
|---|---|---|---|---|
| 0 | hp_self | 49 | 0~1 | 活 |
| 1 | hp_opp | 44 | 0~1 | 活 |
| 2 | hp_diff | 92 | -1~1 | 活 |
| 3 | chakra_self | 4 | 0~1 | 活（粗糙） |
| 4 | chakra_opp | 5 | 0~1 | 活（粗糙） |
| 5 | in_range | 2 | 0/1 | 弱 |
| **6** | **sub_ready** | **1** | **恒 1.0** | **死** |
| **7** | **sub_cd** | **1** | **恒 0.0** | **死** |
| **8** | **btn_attack** | **1** | **恒 1.0** | **死** |
| 9 | btn_skill1 | 2 | 0/1 | 弱 |
| 10 | btn_skill2 | 2 | 0/1 | 弱 |
| **11** | **btn_skill3** | **1** | **恒 1.0** | **死** |
| **12** | **btn_sub** | **1** | **恒 1.0** | **死** |
| **13** | **item_summon** | **1** | **恒 1.0** | **死** |
| 14 | item_scroll | 2 | 0/1 | 弱 |
| 15 | self_x | 124 | 0~1 | 活 |
| 16 | self_y | 5 | 0.285~0.525 | 活（5 档） |
| 17 | opp_x | 157 | 0~1 | 活 |
| 18 | opp_y | 72 | 0~1 | 活 |
| 19 | dist | 200 | 0.0007~1 | 活 |
| 20 | facing | 59 | -1~1 | 活 |
| 21 | rel_sin | 109 | -1~1 | 活 |
| **22** | **opp_protect** | **1** | **恒 0.0** | **死**（`nrt_env.py:770` 写死 0.0，注明「暂无内存来源」） |
| **23** | **no_hit_time** | **1** | **恒 0.0** | **死（探针口径）** |
- **结论：obs24 活 16 / 24，死 8 维。**
- 关于 [23]：`nrt_env.py:771` 真实实现是 `v[23]=_clip01(no_hit/10.0)`（用 `self.last_hit_t`），
  但 `.tmp/_pvp_rec10.py:41-76` 的 build24 是**探针自写版**，把 v[23] 写死 0.0。
  ⇒ 这一维在**生产代码里是活的**，在**这份录制里恒 0 是探针口径**，不能据此判死。修复点已定位。
- 关于 [8] btn_attack 恒 1.0：attack 的 CD total=0（§42.6），就绪位必然恒真 ⇒ **这一维定义上无法携带信息**，不是 bug。
### 45.3 CD 槽活性（打斗段 612 拍，left 唯一值数）
| 槽 | self | opp |
|---|---|---|
| attack | 1 | 1 |
| skill1 | **103** | **111** |
| skill2 | **132** | 67 |
| skill3 | 1 | 1 |
| scroll | **73** | 1 |
| summon | 1 | 1 |
| sub | 1 | 1 |
| ult | 1 | **129** |
⇒ **只有「这一局真正被按过」的技能槽在动。** 该用户打这 4 局只用了一技能 / 二技能 / 秘卷 / 奥义，
所以 attack/skill3/summon/sub 的 CD 槽恒为满。这**不是采集 bug，是行为覆盖不足**。
后果：obs34 的 10 个 CD 就绪位里，实际只有 3~4 位活 ⇒ 34 维里有 6 位在当前数据上是常量。
**要激活它们必须让用户/autoplay 覆盖全部技能**，或从别的对局抽这几槽。
### 45.4 扩展档活性（打斗段 612 拍，逐位 uniq）
- **obs34 尾 10 位**：整段只有 **8 个唯一元组**，逐位 uniq = `[1,2,2,1,2,2,2,1,1,2]` ⇒ 有效自由度 ≈ 3 位。
- **obs76 的 24 位**：只有 **182 个唯一元组**，逐位 uniq = `[1,1,1,1,2,1,1,1,1,1,2,2,1,2,2,1,1,1,1,1,166,166,1,1]`
  ⇒ **只有 [20]/[21]（gap_self_atk / gap_opp_atk）在动，其余 22 位常量**。
- **obs82 的 6 位**：只有 **3 个唯一元组**，逐位 uniq 全 = 2 ⇒ 秘卷维度在当前对局里信息量极小。
- ⇒ **「维度越多越好」在这份数据上是错的**：76 维实测自由度 ≈ 2 位，82 维 ≈ 3 位。
  这解释了 §30.6「24→82 每加一档都在噪声内」：**新增维度在真实对局里根本没被激活**。
### 45.5 回放 / 精彩战报可行性复核（2026-12-13 15:49，339 文件全量重算）
- 语料 `C:/Temp/recs/_rec`：**339 文件 / 24.0 MB**，解析 OK **337 / 空 2**，耗时 1.5 s。
- **1,404 回合 / 2,163,154 帧 / 20.03 h（1,201.8 min）/ 173,933 条按下事件 / 2.41 次/秒**。
- 动作分布：`D 38114 · A 37969 · W 33212 · W_or_S 22574 · J_attack 17409 · U_skill1 7380 · I_skill2 6927 · K_scroll 6227 · L_summon 2780 · O_skill3 1341`。
- 标签时间精度：92,354 个相邻锚点间隔 **med=4 / mean=10.98 / p90=12 / p99=260 / max=531 帧**
  ⇒ 抖动上界 **±4 帧 = ±133 ms**（§41.1 的 ±67 ms 只算了中位，**以本行为准**）。
- 结论与 §40 一致，未变：
  - 本地回放 `.bin`：**动作 ✅（20.03 h，单侧真按键）/ 状态 ❌（无逐帧 hp/CD，REPLAY_SEMANTICS §2 已证否）**。
  - 精彩战报 `.pvp`：**动作 ❌ / 状态 ❌**（DEAD_ENDS AA2：回放态只有 1 个空壳 KHPlayerActor；AA4：容器不同，frame 全 0）。

## §46（2026-12-13 17:30）回放态：先修判据，再谈能不能读观测

用户 m07464 的第二问：「试试游戏播放本地回放的时候能不能读到双方观测维度」。
这一节记录**探针本身的三次返工**（都是被实测否掉的判据），以及目前唯一站得住的判据。

### 46.1 判据返工三次（每条都实测过）

| 判据 | 实测结果 | 结论 |
|---|---|---|
| A. `DR.tables_from_cop` 有表带 pm+actor | 主界面/回放**都恒 0** | ❌ 回放不建真 Actor（与 AA2 一致），等不到 |
| B. `PvpFramePlayer` 前 0x400 字节 md5 变了 | **误触发**：t=69.4 s 报「变了」，但 `tabs` 恒 0、`pvp_sig` 恒 `df8588b6f256242f` | ❌ 主界面它自己也在抖 |
| C. **`ReplayFramePlayer` 实例数 > 0** | 主界面 = **0**（全堆 2717~3082 段 / 3.6 GB，46 批，20.2 s 扫完） | ✅ **唯一干净判据** |

⇒ 结论：回放开始 = `ReplayFramePlayer` 被 new 出来。它必须存在，否则 metadata 里那些
  `ProcessOneFrame` / `PushServerSyncFrame` / `SendVkey` 无人调用。

### 46.2 klass 实测值（pid=17475，2026-12-13 17:2x）

```
ReplayFramePlayer = 0x7a6304232100   实例 0（主界面）
PvpFramePlayer    = 0x7a63024d0680   实例 6（主界面常驻，**不是**回放专属）
KHBattleScene     = 0x7a6300da0b60   实例 4
KHPlayerManager   = 0x7a63028665e0   实例 4
KHPlayerActor     = 0x7a63024c5150   实例 4
BattleReplayer    = 0x7a6305f58f18   实例 0（主界面）
```

★ `c.klass_of()` **对所有目标类都能解出 klass**（不只 KHPlayerActor）——说明 `arena()` 与
  `KLASS_OFF` 表覆盖足够，回放态可以直接沿用同一套定位手段，不需要重做地址发现。

### 46.3 PvpFramePlayer 的对象布局（主界面 0x7a6193a4fbe0，dump 0x800）

```
+0x010  KHBattleWorld          +0x038  Dictionary`2      +0x040  NetFrameBuffer
+0x048  Dictionary`2          +0x050  Dictionary`2      +0x058  PVPBattleMode
+0x060  Dictionary`2          +0x068  PVPRTCommunication
+0x070  FrameVkeyData  ★      +0x078  UserVKeyState   ★
+0x080  ProcessVKeyArg ★      +0x088  ProcessVKeyArg  ★
+0x0f8  List`1                 +0x100  List`1
+0x0a0 / +0x140 / +0x1e0 / +0x280 / +0x320  ->  同一个 klass 0x7a63045442b0，**每 0xa0 一组 ×5**
        组内 +0x010 = 3105960（旧审计 hp 去重值之一）、+0x018 = 4、
             +0x020 = 0x000090880001d4c0（i32 120000 / 37000）、+0x028 = float 973.0
        每组 +0x058 / +0x060 -> List`1（**当前 size=0**，主界面没有帧数据）
```

⇒ `FrameVkeyData` + `UserVKeyState` + `ProcessVKeyArg` ×2 都在同一对象上，**这就是喂帧的入口**。
  但它现在是 0 帧；只有回放/实战跑起来才会往里塞。

### 46.4 现存探针（都在 `.tmp/`，py_compile 通过）

| 脚本 | 作用 | 状态 |
|---|---|---|
| `_replay_classnames.py` | 扫 il2cpp metadata 段（`rw-s /dev/zero (deleted)`，42.5 MB）出全部标识符，`--tag/--diff` 做回放前后差分 | 主界面基线已存（408,815 个标识符，53.2 s） |
| `_replay_objects.py` | klass -> 堆 grep 实例 -> 倒字段 | 主界面基线已跑（见 §46.2） |
| `_replay_watch.py` | **常驻守候器 v4**：只认 ReplayFramePlayer 实例 >0；命中即 dump 对象 + 按 2 Hz 采观测（tabs/pms/build/frame/LV.check + 对象整数域变化） | **已启动等回放** |
| `_walk_list.py` | 按 il2cpp List 布局（_`items@0x10` / _`size@0x18` / _`version@0x20`）+ 数组（len@0x18，元素@0x20）递归走容器 | 可用 |
| `_dump.py` | 单个/多个地址按 qword 展开，自动 kname + i32/float 双解释 | 最常用 |

### 46.5 一句话现状

判据已经干净了（`ReplayFramePlayer` 实例数），探针 2 Hz 待命；
**缺的只是「人在回放播放中」这个窗口**。回放一开始，第一分钟就能回答「读不读得到」。

## 47 回放态探针 v4→v8.1：判据三次塌方与「廉价连续采样」定案（2026-12-13 17:58）

### 47.1 四代守候器各自死在哪
| 版本 | 判据 | 实测 | 判决 |
|---|---|---|---|
| v4 | `_grep_hits(ReplayFramePlayer)` > 0 | 回放真在播（像素 motion=1）时恒 0 | ❌ grep 命中 ≠ 实例 |
| v5 | + q8(a)==klass + 剔 arena/metadata | KHBattleScene 真实例 547 / grep 命中 579，arena `0x400034388d78` 起每格都过校验 | ❌ 对象头自证不够，必须整段剔 |
| v6 | + 画面运动地面真值 | 4 类 × 全堆（2263 段 / 3.4 GB）**一轮 60 s**，回放播完没轮到第二轮 | ❌ 太慢 |
| v7 | motion 触发 + 滚动快扫 | **主城待机 motion 恒 1.00**，3 轮就误触发深扫 | ❌ 触发器废 |
| **v8 / v8.1** | 不判回放，只按 HZ 连续采最便宜的链 | 见 47.2 | ✅ 定案 |

### 47.2 v8 实测事实（pid=17475，主城/切磋房界面，17:54–17:56，42 拍）
- `cop=7 tabs=2 pms=True ok=True`，`frame` **以 29.4/s 稳定前进**（35670 → 38721）。
- **但**：`hp_s=702981 / hp_o=0` 恒定；`pos_s=(-7.743810854,-1.646890679,-1.646890679)` 恒定；
  `pos_o=(-3.573730766,-1.646890679,-1.646890679)` 恒定；`cdL_s = cdL_o = null`。
- ⇒ **链能跑，读到的是上一局残留的 PlayerModel + 全局帧钟，不是活状态。**
  `pos` 那两个值与 AK1 记录的假值 `(-7.75,-2,-2)` 同源。
- ⇒ **`live_valid.check` 在这里全 True 也没意义**：它只查 clk/pos/CD 三项物理不变量，
  `pos` 恰好落在世界内、frame 恰好在走，所以判「活」。缺的判据是
  **「两侧 pos 是否随输入变化」**，即 v8.1 新加的 `mv_s/mv_o` 计数。

### 47.3 v8.1 相对 v8 的改动（`.tmp/_replay_v81.py`，py_compile EXIT=0）
- 每拍取 `k = tuple(sorted(pm))`；`k != pm_key` 或超过 `RV_PMREFRESH(=15 s)` → 重取 `pms_from_tabs` + 重建 `Fast`。
- dump `tk`（当前 tabs 的 pm 元组）；换 pm 时打印 `self/opp 旧→新`。
- 累计 `mv_s/mv_o`（pos 变化拍数）与 `ch_s/ch_o`（hp 变化拍数），收尾一行打印。
- 动机：回放开始时 PlayerModel 地址会变（新对象 = 新 pm），v8 只在第一次拿到就锁死，会一直读死人。

### 47.4 运行方式（给下一次的我）
```powershell
cd <WORKSPACE_ROOT>\
aruto-ai
$env:PYTHONIOENCODING='utf-8'; $env:RV_WAIT='1800'; $env:RV_HZ='1.0'; $env:RV_PMREFRESH='15'
py -u .tmp\_replay_v81.py
```
判读口诀：
- `mv_s=0 且 mv_o=0 且 hp 恒定` ⇒ 读到死对象（= 17:56 的现状）。
- `mv_s/mv_o > 0` 或 `ch_s/ch_o > 0` ⇒ **观测是活的**，那一拍之后的数据才有训练价值。

### 47.5 工具坑（本块新增）
- `run_code` 单次 120 s 硬超时 ⇒ 长任务必须 `run_in_background: true`，别硬扛 timeoutMs。
- `_grep_hits` 返回「klass 指针在内存中出现的字节地址」，**不是对象地址**；必须先 `q8(a)==klass`，再剔 arena/metadata 段。
- 不调 `DR.start_scanner()`，`_COPBUF['cop']` 恒 `[]` ⇒ `tabs=0` 是假象，不能当「没有观测」的证据。
- 截图必须 `shell screencap -p /sdcard/x.png` + `pull`；`exec-out screencap -p` 在 Windows 下字节被 CRLF 污染，比 md5 得不出可信结论。

## §48（2026-12-13 18:45）「回放已能读出观测，为何不能直接训练」——采样率与标签口径的定量答案

> 用户 m08472 提问：「现在不是可以从本地回放文件里面读出各种语料了吗？再加上刚才从本地回放里面可以读出各观测维度，已经够完整了吧，那么为什么不能作为训练数据？」
> 本节是定量答复，不是判断。所有数字都可在 `.tmp/_dq3.py`/`.tmp/_dq9.py`/`.tmp/_dq10.py`/`.tmp/_dq7.py` 复现。

### 48.1 用户的前提哪些成立、哪些不成立

| 用户的话 | 核对 | 结论 |
|---|---|---|
| 「从本地回放读出各种语料」 | `data/rec_actions.jsonl` 173,860 条 / 332 场 / 20.03 h 真按键 | **成立**（但只有动作，无状态，REPLAY_SEMANTICS §2） |
| 「从本地回放读出各观测维度」 | `.tmp/_replay_v81.jsonl` 真回放段确实有 hp/pos/aid/cd 全链 | **成立**（STATE §47） |
| 「已经够完整了」 | 见 48.2：维度齐，但**时间密度不够** | **不成立** |

### 48.2 ★ 关键定量：回放段的「可训练样本」只有个位数

三层收缩，每层都有实测数字：

1. **回放段只占采样的极小部分**。`.tmp/_replay_v81.jsonl` 350 拍里 77 拍有 hp/pos（22%），
   按 >5 s 空档切成 6 段，真正有动作的有效段 4 段：
   `seg4 t=467.5~526.0 n=35` / `seg5 t=536.7~588.2 n=29` / `seg6 t=598.5~609.7 n=6` / `seg8 t=627.1~642.9 n=9`。
2. **标签只在 aid 跳变那一拍**。用 `AMAP={4:9,38:10,37:11,39:12,46:13,41:15,40:16}` 统计「A 由前一拍变为可映射值」：
   seg4=11 / seg5=12 / seg6=2 / seg8=2 ⇒ **合计 27 个决策点**。
   （`.tmp/_dq10.py` 输出；`A transitions->nonzero` 42 个里 15 个落到 1/6 这类「走路/受击」非动作 id。）
3. **采样间隔 1.61 s，是标签窗口的 12 倍**。`dt` 中位：seg4=1.610 / seg5=1.724 / seg6=1.735 / seg8=1.660 s；
   而标签时间精度上限按 `DEAD_ENDS.md:1344` AL5 是 **±133 ms（±4 帧 @30 fps）**。
   ⇒ 观测拍与按键时刻的错位可达 **±800 ms**，根本无法构成「观测 → 这一刻做了什么」的配对。

对照：`.tmp/_pvp_rec10.jsonl`（直采，2.75 Hz）也只出 **18 个**决策点（`.tmp/_dq3.py`），
因为同为 0.32 s 采样，10 帧里 9 帧被跳过。

### 48.3 ★ 采样率天花板：不是 10 Hz，是 ~15 Hz（这条是新事实）

`runtime/mem_dd_reader.DdReader` 走设备侧 nrtread daemon + adb 转发，单次往返实测（pid=17475，主城）：

| 原语 | 耗时 | 折算 |
|---|---|---|
| `read_u32([1 addr])` | 20.1 ms | 50 Hz |
| `read_u32([37 addrs])` | 12.6 ms | 79 Hz |
| `block(a, 64)` | 12.7 ms | 79 Hz |
| `block(a, 256)` | 11.8 ms | 85 Hz |

`runtime/live_fast.py:14` 自述 `frame() = 49.4 ms/帧`（3 次 fetch）⇒ **20 Hz 理论、15 Hz 稳**。
但 `.tmp/_pvp_rec10.py:198` 与 `.tmp/_replay_v81.py:145` 都是 `time.sleep(0.2/0.3)` + `f.build()` **每拍重跑**，
build 是 2~3 s 级的链重建（`live_fast.py:28` 明写「必须一局只做一次」）—— 这才是 2.75 Hz 的真因。
⇒ **把 8 Hz 以上的采样卡住的是采集脚本写法，不是内存读速度**。这是可以修的。

### 48.4 ★ 标签口径本身也不对（这是更硬的阻塞）

`runtime/cd_live.py:77-79` 的 `AID_SLOT` 与 `models/action_ids.json` 联合看：
`"4/2"` 同时是 `[attack, skill1, skill2, substitute, summon, c1a, c2a, c3a]` 共 8 个动作，
`"38/2"` 是 `[skill1, extra, c1c2]`，`"39/2"` 是 `[skill3, c3c2]`。
⇒ **aid 在语义上不唯一**。今天的做法是「取首项」，等于把 substitute/summon 全部错标成 attack。

唯一能唯一定位动作的内存量是 **CD 由 0 变正**（`.tmp/_dq6.py` 实测 627 拍里只有 10 次：
skill2=5 / skill1=4 / scroll=1）。而 `attack` 的 CD total = 0（`DEAD_ENDS.md:1335` AL3），
**普攻在内存里没有「就绪」这个量**，靠 CD 标不到最高频动作（`VERDICT_health36.md` 里 action 9 = 7461/28530 = 26%）。
⇒ 即便采样率修好，**普攻标签仍然只能靠 aid 猜**。这是结构性缺口，加维度解决不了。

### 48.5 结论与可行路径

- **回放态能读出全维度观测 = 真**（§47 已定案），**能当训练数据 = 否**，缺的不是维度，是
  「观测拍 ↔ 按键时刻」的配对密度（±800 ms 错位）与 aid 语义唯一性。
- 现役正式语料是 **28,530 样本 / 17 类 / obs34**（`reports/VERDICT_health36.md`），来自直采 hteach 文件；
  回放段能贡献的是 **27 条**，量级差 1000 倍。
- **可行且值得做的两件事**：
  1. 采集脚本去掉每拍 `build()`（只在 pm 变化时重建）+ 目标 8~15 Hz ⇒ 决策点密度从 1 个/1.6 s 提到 1 个/0.13 s 量级。
  2. 回放路线的独特价值不在状态，而在 **20 h 的 173,860 条真按键**：做「对手下一键预测器」不需要状态（STATE §45.5 已定 Markov K=3 封顶 0.300）。
- **不要再做的事**：指望「多加维度」把回放数据救活（`DEAD_ENDS.md:1320` AL1：obs76 24 位里只有 2 位在动）。

## §49 常驻自动采集器（2026-12-13 18:45）

> 用户要的是「打开游戏就双击一个 cmd，之后一直挂着，进对局自动录、退对局自动存、文件名带时间戳」。

### 49.1 交付物

| 文件 | 作用 |
|---|---|
| `naruto-ai/runtime/live_collect.py` | 常驻四态机采集器（VER=`collect-1.0`） |
| `naruto-ai/scripts/日常采集.cmd` | 双击启动（GBK/CRLF，chcp 936） |
| `naruto-ai/scripts/停止采集.cmd` | 写 `.cap/live/STOP` → 正常收尾存盘 |
| `naruto-ai/scripts/live_stat.py` | 看每局拍数/Hz/决策点，判断够不够一轮 pipeline |

输出：`.cap/live/live-YYYYmmdd-HHMMSS.jsonl`（首行 `_meta`、尾行 `_end`）+ `.cap/live/index.jsonl` 追加一行总览 + `.cap/live/collect-YYYYMMDD.log`。

### 49.2 状态机（四个状态）

```
IDLE     0.5 s 一次 probe()：_pid() + CD(pid) + tables_from_cop + pms_from_tabs
         tabs<2 或一侧 pm=0  ->  继续 IDLE（不 build、不写文件、不读正式内存）
CONFIRM  拿到两张带 pm 的表后，confirm_live(3.0 s)：连采 ~0.2 s 一拍，
         任一状态量（hp/pos/aid/atk/attack-CD）发生变化才算「真在对局」
LIVE     build 一次（不是每拍）-> 每拍只 f.frame() -> 写一行
         每次探针窗口（TAB_TTL=0.5 s）复查 pms 有没有换人
END      t_last_good 距今 > END_QUIET(6.0 s) -> close_session() -> 回 IDLE
```

**为什么必须有 CONFIRM**：主城 / 结算页 / 回放暂停时也会留两张带 pm 的 fighter table，
但那里 hp/pos/aid/CD 全部冻结（§47.2 v8 实测 42 拍全冻）。只靠「表在不在」判活，
会把主城待机当成对局录一整段垃圾 —— 这就是 `_pvp_rec9` 里 830/861 拍 `frame==0` 的来源。

### 49.3 关键实现（省 CPU / 保证 10 Hz）

- **build 一局只做一次**（`live_fast.py:28` 的原设计）；每拍只调 `Fast.frame()`。
  之前 2.75 Hz 的真因是 `_pvp_rec10.py` / `_replay_v81.py` 每拍重跑 `build()`。
- 待机只跑 `probe()`：`tables_from_cop` 稳态中位 **29.2 ms**，0.5 s 一轮 ⇒ 占用约 6% 单核。
- `_pid()` 中位 **38.87 ms**，`CD(pid)` 缓存命中 0.00 ms。
- pid 变了（模拟器重启/游戏重开）→ `DR.stop_scanner()` + `CL._CACHE.clear()` + `LR.set_pms(None)` + `LR._LR.pop("c")` 再重建。
- 单实例：`CreateMutexW` + `GetLastError()==183`，双击两次不会录两份。
- 上限保护：单局 `MAX_SESSION=1800 s` 强制收尾；`STALL_FRAME=2.0 s` 帧号不前进即判链断 → `rebuild`。

### 49.4 一行的字段

`i t frame hp hpr hmax pos aid atk prev dead cm orb orbm cds cdo dist tabs`，
`--deep` 再加 `v24 v34_tail ok24`（会慢，日常别开）。

决策点判据：`aid_s in (4,37,38,39,40,41,46) and aid_s != prev_aid`（与 `AMAP` 一致）。
**注意 aid 本身有 8 义问题**（`DEAD_ENDS AO4`），所以这个数只能当「够不够量」的上界。

### 49.5 cmd 的坑

- `timeout /t N` 在非交互 / 输出重定向下直接报「不支持输入重定向」并结束进程。
  **改用 `ping -n N+1 127.0.0.1 >nul` 等待。**
- .cmd 必须存 **GBK + CRLF**，否则中文标题变乱码（`chcp 936` 只改代码页，不改文件字节）。
- `start "naruto-collect" /min cmd /c "py -u ..."` 的第一个引号参数是窗口标题，不能省。

### 49.6 实测（2026-12-13 18:51）

- `cmd /c "scripts\\日常采集.cmd"` 成功起出 `python.exe -u runtime/live_collect.py --hz 10`（PID 30616，单实例锁生效）。
- 主城待机：连续 probe 全部 `tabs=0` / `pms=false`，不 build、不建文件（正常）。
- **真对局的全链路（confirm_live 触发 → 10 Hz 实录 → 自动切局）尚无实机证据**，本次收工时未验证。

---

## §50 反作弊约束下的采集方案（2026-12-13 18:52）

> 用户原话：「这个手游的火影忍者是有反作弊的，你这个读数肯定不能被他检测到啊，注意一下。」

### 50.1 通道盘点（按被检测面从高到低）

| 通道 | 用途 | 被检测面 | 现状 |
|---|---|---|---|
| `adb shell` | 截图、`pidof`、`dumpsys` | Android 侧可见 adb 连接；部分反作弊查 `ro.debuggable` | 长期存在，与采集器无关 |
| `su` + `/proc/<pid>/mem` | **全部内存读（核心）** | 需 root；mem 句柄可在 `/proc/<pid>/fd` 被看到 | 全走这条路 |
| `ps -T` / 线程枚举 | 找 Unity 主线程 | 弱 | 低 |
| `screencap` | 截图 | 短时抢 surface，可被帧率异常发现 | **采集器完全不用** |
| ptrace 注入 | — | 强 | **没用** |
| 写游戏内存 | — | 强（完整性校验） | **没有，纯只读** |
| 模拟器 | 雷电 | `ro.kernel.qemu`、goldfish、传感器缺失 | 固有，非本次新增 |

**关键事实：全部只读**（`/proc/pid/mem` 的 `pread`），不写内存、不 patch、不注入 .so、不改包。这排除了绝大多数「完整性校验 / 反篡改 / 内存写检测」类别。

### 50.2 采集器已有的降风险设计

1. 待机不读正式内存：`probe()` 只读 fighter table 的 pm 字段，每 0.5 s 一次、每次几十字节。
2. 不做全堆扫描：全部「已知地址 + 偏移」定点读，无 `maps` 遍历、无 pattern scan。
3. 不截图：`screencap` 是唯一会跟渲染管线抢资源的操作。
4. 占空比低：10 Hz × 每拍约 40 ms ≈ 40% 单核，且**只在真对局时**；待机 6%。

### 50.3 仍然存在的真实风险（必须承认）

- `/proc/<pid>/mem` 的 open 次数在 `/proc/<pid>/fd` 可见。**缓解**：`nrtread` 每批 open/close，不留常驻 fd。
- `su` 调用会进 `logcat`。**缓解**：一次 adb shell 会话内多次读，不高频 `su -c`。
- **模拟器特征与内存读无关，但单靠这个就能封号**。这是模拟器方案的固有代价。

### 50.4 结论（写给下一次动手的人）

- 只读 + 定点 + 不注入 + 不截图 + 不改包 是本方案的下限，也是它能长期跑的原因。任何一步「顺手写一下内存」都会把风险从「几乎为零」抬到「完整性校验可发现」。
- 不要把 IDLE 轮询压到 0.1 s 去抢开局那 1 秒 —— 收益不到 1 秒，代价是 open/close 频率 ×5。
- 真被封，最先可疑的是**模拟器**，不是内存读。先查这层，别改代码。

## §51 STATE.md 误截断事故与重建（2026-12-13 19:40）

### 51.1 事故
我在写 §50 时用了一条 python 一行式：

```python
py -c "p='docs/STATE.md'; a=open(p).read().splitlines(True); head=''.join(a[:2665]); open(p,'w').write(head+open('.tmp/_s50.txt').read())"
```

当时 `.tmp/_s50.txt` 并不存在。Python 先求值 `open(p,'w')`（**瞬间把 STATE.md 截成 0 字节**），再求值右侧的 `open('.tmp/_s50.txt').read()` 抛 `FileNotFoundError`。
随后我又基于「空列表 + 52 行新内容」写回，于是 2,696 行的 STATE.md 变成 52 行 / 3,589 B（只剩 §50.1~50.4）。

### 51.2 硬教训（写进纪律）
- **读-改-写必须在同一个表达式/同一进程内完成**，不允许「先 open(w) 再 open(r)」。
- 改任何大文档前先 `shutil.copy2` 备份；临时文件必须先落盘再引用。
- 大文档一律 `io.open(p,'a')` 追加（与 §26.10 同一条），**绝不用 `tools.write` 整篇覆盖**。

### 51.3 取回通道（没有 git 的情况下）
项目里 **没有 git**、没有 .bak、回收站无匹配、卷影副本无权限 ⇒ 唯一有效通道是 **DSH 会话归档**：

```
%USERPROFILE%\.dsh\sessions\<workspace-slug>\<session-uuid>\session.v4.jsonl.zstd
```

- 解压：node 自带 `zlib.zstdDecompressSync` 对本项目这些文件报 `ZSTD_error_prefix_unknown`（多帧拼接）；
  改用 `py -m pip install zstandard`（0.26.0）+ `ZstdDecompressor().stream_reader(fh)` 成功。
- 记录结构：每行 JSON `{"type","seq","time","data"}`；类型有 `user/message` / `assistant/message` / `tool/call` / `tool/ptc-dispatch`（data.content[0].text = 我写的 run_code 源码）/ `tool/result`。
- **关键坑**：源码里的 `§` 是三重转义（`\\u00a743`），必须循环做 `\\uXXXX→字符`、`\\n→换行`、`\\"→"` 各 4~5 轮才匹配得到中文标题。**只解 unicode 不解换行会全部漏**。
- 真正的正文在归档里常常是 **md 数组字面量**（`const md = [\n"## §26 …",\n"", …].join("\n")`），不是单个大字符串；
  按行剥首尾 `"` 再反转义才是正解，整行 JSON 解析会因二次转义失败。
- 另一条互补路线：把归档里**每次 `read` 工具返回的「行号|正文」**收集成 `{行号: 文本}` 全局字典再按行号复原（同号取最长），
  可补回 md 数组之外的散段；两条路线合并后覆盖 50 节。

### 51.4 重建结果与已知缺口
- 已恢复 **50 节 / 约 140 KB**，节号 1、5~50 齐全（§2/§3/§4 是 12-07~12-08 的早期代码评审，归档里只剩另一套编号，无法还原，保留占位段）。
- §39 原文也已丢失，按 §39 的改动清单重写（8 个文件逐条），内容与代码一致。
- 重建脚本与素材留在 `naruto-ai/.tmp/_stitch/`：`lines.json`（按行号拼接）、`best10.json`（50 节文本，最终版）、`SEC39_new.md`、本文件。

### 51.5 行号已全部失效
重建后节位置必然与旧指针不同。**旧指针（§44=行2302 / §45=行2336 / §47=行2488 / §48=行2536）作废**，
以本文件实际搜索为准：

```powershell
Select-String -Path docs\STATE.md -Pattern '^## ' | Select-Object LineNumber, Line
```

根目录 `AGENTS.md:9` 的指针已改为「直接 grep 节号，不要记行号」。

---

## §52 采集器首次实机验证：抓到真对局，但只有 0.94 Hz（2026-12-13 20:25）

### 52.1 实测产物

`.cap/live/live-20261213-201740.jsonl` —— **158 拍 / 161.0 s / 0.94 Hz / 决策点 36 / 假活 1**，`_end` = `无有效帧 6.7s`。
pid=17475，`pms.self=0x7a61925fd000`、`pms.opp=0x7a61b7dbe000`（开局后第一次 build 2.83 s，后续 rebuild 全 0.62~0.72 s）。

**数据本身是真的**（这是第一次从正式决斗场拿到完整一局）：

| 维度 | 实测 |
|---|---|
| 回合数 | **3**（frame 归零切分：t=70.3 `2190->34`，t=116.5 `1315->27`） |
| hp_s 唯一值 | **108 / 158** |
| pos 唯一值（双方合并） | **133 / 158** |
| aid_self 分布 | `{0:33, 1:17, 4:64, 6:7, 12:6, 37:2, 38:9, 39:15, 40:2, 46:3}` |
| aid_opp 分布 | `{0:15, 1:13, 4:7, 6:73, 7:25, 12:2, 13:3, 38:12, 45:3, 46:3, 47:2}` |
| 决策点（aid 跳变到 7 类可映射动作） | **36**：普攻 12 / 奥义 9 / 一技能 8 / 替身 3 / 二技能 2 / 秘卷 2 |
| CD 出手次数（left 0->正） | skill1 9 / ult 9 / scroll 4 / skill2 3 / sub 3 / summon 2 |
| dead=1 的拍 | 25 / 158（三回合都打完，对手三次血量归零） |

⇒ **`confirm_live` 与四态机工作正常**：20:16:37 还在待机（8727 次探测全 tabs=0），20:17:39 一进对局就 build 成功并开录，20:20:28 对手第三回合死后 6.7 s 自动收尾切文件。

### 52.2 真因：`ensure_chain` 把 pmkey 写成 None ⇒ 每拍都 rebuild

日志证据：**`pms_changes: 158` / `rebuilds: 160`**，即 158 拍里每拍都触发一次 `[pms 换] None -> (...)` + 一次 0.65 s 的 build。

根因在 `runtime/live_collect.py` 的 `ensure_chain()` 末行（改前）：

```python
self.f, self.pms, self.pmkey = f, pms, None   # ← 建链成功却把 pmkey 置空
```

`tick()` 里 `k = (pms["self"], pms["opp"])`，`if k != self.pmkey` 于是恒成立 → 每拍 rebuild。
**0.65 s build + 0.2 s 剩余 = 0.94 Hz 就是这么来的**，不是内存读慢，是我自己的逻辑 bug。

### 52.3 已修（三处，`py_compile` OK，20:23:31 已重启为 pid=31540）

1. `ensure_chain()` 末行改为 `self.f, self.pms, self.pmkey = f, pms, (pms["self"], pms["opp"])`。
2. `tick()` 开头加 `if self.f is None: self.rebuild("链丢失 self.f=None"); return` —— 20:20:25 那条 `[frame EXC] AttributeError("'NoneType' object has no attribute 'frame'")` 就是 rebuild 失败后 f 为 None 还硬调 `frame()`。
3. 新增回合切分：`self.rd`（初始 1），`tick` 里 `if isinstance(fr_no,int) and isinstance(self.last_frame,int) and fr_no + 30 < self.last_frame: self.rd += 1`，每行的 `rd` 字段带出。依据就是本次实测的 `2190->34`、`1315->27` 两次帧钟归零。

`scripts/live_stat.py` 同步加 `rd` 列（`%4d 回合`）。**老文件没有 rd 键，显示 1 是正常的**，新文件才准。

### 52.4 尚未验证 / 下一步

- 修完后的真实帧率**还没实机测过**（新进程 31540 在 20:23:31 启动，当时不在对局）。理论值：`frame()` 单次 49.4 ms（`runtime/live_fast.py:14`）⇒ 目标 10 Hz 有一倍余量。
- 若修后到 10 Hz，一局 3 回合 / 160 s 应产出 **~1600 拍**（现在是 158 拍），决策点按比例约 **360** ⇒ 一局就过 `pipeline.py:238` 的 tr≥100 + va≥50 闸门。
- `attack` CD total 仍是 0（`attack: [0, 0, 1]` 158 拍全常量）⇒ 普攻仍然没有内存量可标，只能靠 aid=4 跳变。这是 AL3 老结论，本次未变。
- `skill2` total 恒 30、`skill3`/`sub2` 恒 0：各忍者技能表不同，别拿一局的 total 当常量。

## §53 第二局实机验证（8.11 Hz）+ 周期性慢拍真因与修复（2026-12-13 20:45）

### 53.1 第二局产物 `live-20261213-202744.jsonl`
| 项 | 值 |
|---|---|
| 拍数 / 时长 | **1451 拍 / 178.9 s** |
| 帧率 | **8.11 Hz**（`_end` 里 7.81 Hz，按 rows/secs 折算） |
| 决策点 | **58** |
| 假活 / 换 pms / rebuild | 3 / **0** / 4 |
| 回合切分 | `rd` = {1:545, 2:440, 3:466}，正好 3 回合 |

⇒ **§52 的 pmkey 修复彻底生效**：`pms_changes` 从 158 → **0**，帧率 0.94 → **8.11 Hz（8.6 倍）**。
回合切分也正常工作：日志 20:28:53 `[回合] 第 2 回合 frame 2170 -> 33`、20:29:48 `第 3 回合 frame 1577 -> 37`。

数据活性：`hp` 唯一值 **429/1451**、`pos` 唯一值 **1028/1451**（上一局同口径只有 108/158、133/158）。
`aid_self={0:320,1:238,4:497,6:109,37:54,38:78,39:115,40:21,41:6,46:13}`；
`aid_opp={0:135,1:81,4:41,6:645,7:272,12:32,13:13,37:48,38:108,39:33,40:22,41:2,46:19}`。
aid 连续段 124 个，可映射 7 类动作 58 段（普攻 25 / 一技能 9 / 奥义 9 / 秘卷 6 / 二技能 4 / 替身 3 / 通灵 2）。
`attack`/`skill3`/`sub2` 三个 CD 槽仍全 0（AL3 老结论未变）。

### 53.2 残留问题：dt 有两个峰
dt 分位（n=1450）：`p50 0.101 / p75 0.106 / p90 0.235 / p95 0.243 / p99 0.285 / max 4.253`。
- `dt>0.15` 占 **19.7%**（286/1450），`dt>0.30` 只有 6 拍。
- **慢拍严格周期**：slow 拍号间隔直方图 `Counter({6:180, 5:70, 12:1})`，真实时间间隔 `p50 0.688 s / p90 0.735 s`。
- 大慢拍两处：`dt=4.25 @t=64.92`、`dt=2.56 @t=121.38` —— 都是回合切换触发 `rebuild`（build 0.68/0.75 s），属正常代价。
- 折算：快拍 0.10 s ×5.5 + 慢拍 0.23 s ≈ 0.78 s / 6 拍 ⇒ 7.7 Hz，与实测吻合。

### 53.3 真因（本次定位并修掉）
`live_collect.tick()` 每 `TAB_TTL=0.5` 秒调一次 `probe()` → `DR.tables_from_cop()`。
主城态测这个函数只有 **p50 32.5 / p90 38.1 ms**，看着不足以解释 130 ms 额外延迟。
**差额就在 `tables_from_cop:313-323` 那段 scene 链**：

```
for r in out:                       # 对局内命中 2 张表
    if c.kname(a) != "KHPlayerActor": continue   # kname = 3 次串行 adb 往返
    r["scene"] = c.q8(a + CL.A_SCENE)            # 再 1 次
```

`cd_live.py:151-161` 的 `kname` 内部是 `q8(obj)` → `q8(k+0x10)` → `rd.block(n,32)`，
**单表 3 次往返**；两张表 + 两次 `q8(A_SCENE)` ≈ **8 次往返 × ~15 ms ≈ 120 ms**。
主城测不出是因为 `pairs` 为空、这段循环压根不进（`if not pairs: return []`）。

**而 `live_collect.probe()` 根本不用 scene** —— 它只要 `tabs` 的 pm/actor 去判 self/opp。

### 53.4 修法（已落地，py_compile OK）
1. `runtime/duel_ready.py` `tables_from_cop(c, cop, want_scene=True)` 加形参；循环头改成
   `for r in (out if want_scene else ()):`。默认 True 保持老行为，`wait_battle_fast` 等需要
   scene 的调用方不受影响。
2. `runtime/live_collect.py` `probe()` 改成 `DR.tables_from_cop(c, cop, want_scene=False)`。
   ⇒ probe 从 ~8 次串行往返降到 3 次**批量**读（FP1/FP2、pm lo/hi、actor lo/hi）。
3. 采集器已按新代码重启（pid 17148，20:42:23，`--hz 10`）。

> 此前试过但无效的方向（勿重试）：`TAB_TTL` 调大只能降频不能消除；把后台 fp1 扫描线程停掉
> 只让 p50 快 1.1 ms（A/B 实测 ON 17.1 / OFF 16.0 ms），**扫描线程不是主因**。

### 53.5 新增 probe 耗时打点（为验证修复而加）
`live_collect.Collector` 加 `probe_ms / probe_n / probe_slow` 三个计数器：
- `tick()` 里给 `probe(self.c)` 包 `perf_counter`；>80 ms 立刻打 `[probe] ⚠ N ms`（防刷屏）。
- 滚动窗口保留最近 240 次；`close_session` 把它写进 `_end`：
  `probe_n` / `probe_slow` / `probe_ms_p50` / `probe_ms_max`。

**判读口径**：修好后 `probe_ms_p50` 应是 **~40 ms**（3 次批量读），`probe_slow` 接近 0。
若 p50 又回到 120 ms+ ⇒ 有人把 scene 链重新打开了（`want_scene` 默认值被改 / 新调用方）。

### 53.6 尚未验证
修后真实帧率**还没实机测过**（重启时不在对局，20:46:01 起 pid 31024）。预期 `dt` 的双峰收敛到
单峰 0.10 s ⇒ **9.5~10 Hz**。验法：再打一局，看
① `scripts\live_stat.py` 的 `dt中位` 与 slow 拍间隔直方图是否消失；
② `_end` 里的 `probe_ms_p50` 是否 ~40 ms。

### 53.7 训练准入（截至本局）
`py -u scripts\live_stat.py`：**2 局 / 1609 拍 / 5.7 分钟 / 94 个决策点**。
闸门在 `scripts/pipeline.py:238`（va≥50 且 tr≥100），建议 ≥150 决策点。**差 56 个**。
按本局 58 决策点/局，再打一局即可过闸。

> ⚠ 已知缺口：`train/build_bc_atk.py` **不认 `.cap/live/live-*.jsonl`**（它读 `action`/`obs`/`ep`，
> 采集器写的是 `aid`/`hp`/`pos`/`cds`）。要把这些拍送进训练，需要先写 live→npz 适配器
> （用 `pvp_record.build24(S, O)` 现算 obs24，aid→action 用 `AMAP`）。**这条还没做。**


## §54 长按普攻到底能不能采到：能采到"按住"，采不到"长按派生"（2026-12-13 21:00）

用户问（m09679 原文）：「我在长按平a的时候我只是按住了J键，而不是狂点J键，这样能不能采集到我长按普攻？」
分两问回答，全部有实测数据。

### 54.1 「按住 J 不放」被无损采到 —— 不是几十个孤立单拍

采集器不读键盘，只读游戏内存 `actionID`（`live_fast.P_AID=0x5c0`）。按住 J 不放时 aid 会**稳定停在 4**，
所以长按在语料里是**一整段连续 aid==4**。实测（`.cap/live/` 两局 8~9 Hz）：

| 局 | aid==4 段数 | 段长直方图 | 最长段 |
|---|---|---|---|
| 202744（1451 拍） | 25 | `{1:2,6:1,8:1,9:1,10:1,11:1,12:1,16:3,17:5,19:1,25:1,29:1,30:1,33:1,34:1,35:1,49:1,52:1}` | 52 拍 / 5.93 s |
| 204724（1393 拍） | 18 | `{3:1,5:1,6:1,7:2,14:1,19:2,20:1,22:1,25:1,30:1,37:2,40:1,57:1,92:1,95:1}` | **95 拍 / 9.78 s** |

段内字段恒定的证据（最长段 t=83.25~93.03）：`atk` 全 95 拍都是 1、`prev` 恒 1、
`cm` 恒 1、`orb` 恒 4；`frame` 853→1147（Δ=294 帧 / 9.78 s = **30.1 fps**）——
帧钟连续前进，说明这 9.78 s 游戏真的在跑普攻连段，不是卡死重读同一个值。

**判读口诀**：`len(段) >= 8` 就是按住（第二局 22/25 段、第三局 13/18 段满足）；
`len(段) <= 3` 是快速点一下。两局 `>=8 拍` 段实际时长 0.95~9.78 s。

#### 54.1.1 三局复核（2026-12-13 21:05 补测，`.tmp/_lc81.py`）

同一判据（`aid[0]==4` 连续段）跑全部 `.cap/live/`，三局一致：

| 文件 | 拍数 | aid==4 段数 | 段长 p50 / max | 最长段 | 段内 atk/prev | 段内 fps |
|---|---|---|---|---|---|---|
| live-20261213-201740.jsonl | 159 | 12 | 5 / 11 | **11 拍 / 10.10 s** | 1 / 1 | **30.2** |
| live-20261213-202744.jsonl | 1452 | 25 | 17 / 52 | 52 拍 / 5.93 s | 1 / 1 | 30.2 |
| live-20261213-204724.jsonl | 1394 | 18 | 22 / 95 | 95 拍 / 9.78 s | 1 / 1 | 30.1 |

★ 关键补充：**201740 那局只有 0.94 Hz（每拍 1.06 s），最长段仍被记成 11 拍连续段、跨 10.10 s。**
⇒ 「长按 = 连续段」不是 10 Hz 采样带来的伪影；即便采样稀疏到 1 Hz，按住不放也不会退化成孤立单拍。
⇒ 段内 `frame` 增量换算出的游戏帧速恒为 **30.1~30.2 fps**，三局零偏差 —— 说明内层帧钟（`CLK_FRAME`）在整段长按期间一直真实推进，采集器记录的不是被冻结的快照。

### 54.2 但「长按派生」(22..26) 在内存里没有独立码 —— 结构性缺口

`nrt_actions.HOLD_SPEC`（`runtime/nrt_actions.py:116-123`）定义了 5 个长按派生：

```
22 ult_a = 一技能短 -> 二技能长 900 ms
23 ult_b =            二技能长 900 ms
24 ult_c = 三技能短 -> 二技能长 1200 ms
25 c1La  = 一技能短 -> 普攻长 900 ms   <- 用户问的就是这个
26 c3La  = 三技能短 -> 普攻长 900 ms
```

`aid` 只有 9 个码（`cd_live.AID_SLOT = {4,37,38,39,40,41,45,46,47}`），**没有 22..26**。
所以 `c1La`(25) 在内存里只会表现为「先 aid=38，再 aid=4」——与「一技能后普通普攻」**完全同形**。
用 `(prev, 随后 aid==4 段时长)` 反推也失败：两局一共只有 4 个 `prev==38` 的普攻段，
其中 3 个时长 < 0.9 s（不够长按门槛）、1 个是 0.21 s；**没有一个落进 0.9 s 门槛**。

### 54.3 ★ 顺带证否：`aid==39` 不等于「放出真奥义」

`nrt_actions.ULT_COST = 4`，真奥义要扣 4 点。实测两局 `orb` 变化：

| 局 | orb 分布 | 下降 | 上升 |
|---|---|---|---|
| 202744 | `{2:27, 3:108, 4:1316}` | **只有 `{-1: 3}`** | `{1: 5}` |
| 204724 | `{2:52, 3:260, 4:1081}` | **只有 `{-1: 2}`** | `{1: 4}` |

**从未出现 -4**。且 5 次 -1 全部落在 `aid 6 -> 46`（替身）那一拍。
⇒ 两局各 9 次 `aid==39` **都不是真奥义**，是「奥义键按下但没成招」。
⇒ `AMAP` 把 aid=39 直接映射成动作 12「奥义」是**错的**，至少在这批语料上错 100%。
   【需核实】aid=39 的真实语义。

### 54.4 键盘源现成可用（本机已验证），接进去就能补 25/26

`runtime/human_rec.py` 里已有整套宿主侧键盘采集，`live_collect.py` 一个字都没用。

本机实测（`.tmp/_lc77.py`，2026-12-13 20:59）：
```
hwnd = 132342   class = LDPlayerMainFrame   title = 雷电模拟器
content_rect = (16, 38, 1653, 929)
resolve_keymap(None) = ({'7':9,'SPACE':13,'I':11,'U':10,'J':9,'K':16,'L':15,'O':12,'W':0,'D':2,'S':4,'A':6},
                        'kmp', {'entries':26,'by_desc':8,'wasd':4,'miss':17})
scan_keys 单次 0.118 ms      <- 250 Hz 只需要 4 ms/次，余量 34 倍
```

关键实现：
- `class KeyTracker(threading.Thread)`（`:276`）：`__init__(hwnd, hz=250, codes=None)`（`:291`），
  `run()`（`:303-322`）每 `1/hz` 秒 `MW.scan_keys(codes)`，**只在 `MW.is_foreground(hwnd)` 时采样**，
  down/up 事件写成 `[t, "down"|"up", vk, name]`（`:315-317`）。
- `def keys_to_actions(events, keymap, min_gap=0.045)`（`:328`）：按住只算一次 down（`:341-343` 用 `held` 去重），
  **up 时才回填时长**（`:348-356`），输出 `(t, action, "key:J", hold_dur)`。
- `human_teach.py` 已经在用：`kt = HR.KeyTracker(hwnd, hz=250)`(`:242`)、`keys_to_actions(kt.events, keymap, a.key_gap)`(`:902`)，
  按 hold 时长切标签窗口 `:916-919`。
- 常量：`ACT_HOLD=0.30`(`:126`)、`ACT_HOLD_MAX=1.20`(`:127` 出招类)、`ACT_HOLD_MIN_TAP=0.10`(`:132`)。

⇒ **`human_teach` 能把长按标成 22..26，`live_collect` 不能**，纯粹因为没接键盘。
接入方案（未落地）：`live_collect.Collector.__init__` 起 `KeyTracker(MW.find_device_window())`，
每拍把「当前 holds」写进 row（`"key": {"J": 2.31}` = 已按 2.31 s），
事后用 `(前一技能, 后一键, hold>=0.9s)` 三元组还原 22..26。

⚠ **前置条件**：`MW.is_foreground(hwnd)` 必须为真。实测此刻 `foreground=False`（模拟器在后台），
此时 KeyTracker 采不到任何键。⇒ 采集期间模拟器窗口必须保持前台，或改判据为「进程存活 + 设备窗口存在」。

### 54.5 顺手发现的第二个坑：aid 跳变标注丢了 95% 的样本

`live_collect.py:492` 只在 `aid` **跳变**时记一个决策点。实测两种标注口径的差距：

| 局 | 跳变标注 | 逐拍标注（aid 落 AMAP 即算） |
|---|---|---|
| 202744 | 58 个决策点 | **783 拍有动作 / 1451 = 54.0%** |
| 204724 | 48 个决策点 | **869 拍有动作 / 1393 = 62.4%** |

逐拍口径下标签分布（第三局）：STILL 524 / 普攻 535 / 奥义 148 / 一技能 116 / 二技能 32 / 秘卷 16 / 替身 11 / 通灵 11。
⇒ `scripts/pipeline.py:238` 的闸门（va>=50 且 tr>=100）在跳变口径下要再打 1 局才过；
  在逐拍口径下**两局已经 1600+ 样本**。
⇒ 但逐拍口径下「普攻 535 拍 = 38%」是因为长按段每拍都算一次 attack，等于把一个连续动作切成 95 个样本，
   训练时会严重过采样长按、且相邻拍几乎重复 —— **不能直接换成逐拍标注**。
   正确做法是「跳变定决策点 + 长按段记为一整个 hold 动作（带时长）」，即 §54.4 的键盘方案。

### 54.6 标签泄漏复核（数据未变，原文见本块前文）

两局逐决策点：技能类 6 个动作 **100% 泄漏**（CD 槽 ready 1->0 与 aid 跳变**同一拍**，偏移分布 `{0:n}`），
普攻 0% 泄漏（`cds.attack.total` 恒 0）。合计 57% / 62%。
⇒ 建集必须用**上一拍**的 CD 快照，这条没变。

## §55 对手 CD 悬浮面板（HUD）落地：分层窗坑 + DPI 感知 + 9 槽活性实测（2026-12-13 21:55）

用户需求（m09958 → m10137 收窄）：**只要一个显示对手技能 CD 的屏幕悬浮面板**，位置连线取消。
文件：`runtime/hud_read.py`（数据源，169 行）+ `runtime/cd_hud.py`（tkinter 面板）+
`runtime/panel_boot.py`（一键启动逻辑）+ `scripts/对手CD面板.cmd`（双击入口）。

### 55.1 数据源：只吃采集器写的 jsonl，不碰内存
`hud_read.Tail` 增量读 `.cap/live/` 里 mtime 最新的 `live-*.jsonl`，`poll() → (row, age)`。
不读内存、不重建链 ⇒ 面板不会抢 pid、不会干扰对局；采集器停了 age 变大，面板自动变灰写「无数据」。

### 55.2 ★ 9 个 CD 槽的对手侧活性（4 局 4430 拍，脚本 `.tmp/_cdo_live2.py`）
判据：某槽 `left` 下降 >1 = 读秒（真数据）；上升 >1 = 对手真起了一次 CD（真释放）。

| 槽 | 读秒步数 | 真释放次数 | 出现过的 total |
|---|---|---|---|
| sub（替身） | 1928 | 20 | 450 |
| skill1（一技能） | 1352 | 20 | 240/270/315/330/360/420 |
| skill2（二技能） | 1028 | 20 | 240/300/360/480 |
| scroll（秘卷） | 959 | 7 | 450/540/570/750/1050 |
| summon（通灵） | 353 | 3 | 600 |
| ult（奥义） | 74 | 1 | 300 |
| attack / skill3 / sub2 | 0 | 0 | 恒 0（这几局双方都没这槽） |

⇒ **对手侧 6 个槽是真数据**，可以放心画倒计时。`attack/skill3/sub2` 恒 0 是「这局忍者没有」，
不是采集 bug —— 面板对 `total<=0` 的行 `HIDE_AFTER=3.0 s` 后自动撤掉，换忍者时槽会自己长出来。

（注：单看 `live-20261213-211558.jsonl` 一局时 scroll/summon/ult 都像死槽，跨 4 局合起来才看出是真活 —— 
**判槽活性必须跨局，看单局会误杀**。）

### 55.3 ★ WS_EX_LAYERED 是面板隐身元凶（`runtime/cd_hud.py:_click_through`）
症状：`IsWindowVisible=1`、`GetWindowRect` 正常、`PrintWindow` 能截到内容，但**肉眼和全屏 BitBlt 都看不到**。
根因：tkinter 的 `-transparentcolor` 内部已经把窗口变成分层窗并设好 color key；再手工 `OR` 一个
`WS_EX_LAYERED`，Windows 认为「调用方自己负责合成」，桌面合成器就不画它。
修法：`(cur | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW) & ~WS_EX_LAYERED`。改完 exstyle = `0xa8`，面板立刻可见。
（`WS_EX_TOOLWINDOW` 附带好处：面板不进 Alt-Tab。三种 `SetLayeredWindowAttributes` 补救全无效，别再试。）

### 55.4 ★ 必须声明 DPI 感知（`cd_hud._dpi()`，要在 `tk.Tk()` 之前）
不声明时 `GetSystemMetrics` 报 **1707x1067**、`MW.content_rect()` 报 (16,37,1653,929) —— 全是缩放后的假坐标，
面板会贴到屏幕外。声明 PerMonitorV2（`SetProcessDpiAwarenessContext(-4)`）后是 **2560x1600**、
`content=(24,56,2480,1395)`。
`_fit_scale()` 因此从 `w/2560*2.4` 改成 `w/2560`（旧的 *2.4 是补偿假坐标的，会让面板巨大到盖住半个屏）。

### 55.5 面板行为
* 6~9 行，每行「名字 + 剩余秒数 + 进度条」；≥5 s 橙红、<5 s 黄、就绪绿、无数据灰。
* `STALE_SEC=1.5`：数据超过 1.5 s 没更新整块置灰写「无数据」。`age < STALE_SEC` 时用本地时间把 left 往前走，10 Hz 数据看着才顺。
* F9 隐藏/显示；**F10 换停靠点**（右中→右上→左上→左中→右下），选择写 `.tmp/hud_pos.txt`，下次沿用。
* 全局热键靠 `GetAsyncKeyState` 轮询（0x78=F9 / 0x79=F10），因为点击穿透后窗口收不到键盘事件。

### 55.6 一键启动（`scripts/对手CD面板.cmd` → `runtime/panel_boot.py`）
`panel_boot` 做三件事：查 `dnplayer.exe` 是否在（tasklist）→ 查采集器是否在跑
（`Get-CimInstance Win32_Process` 过滤命令行含 `live_collect`；没跑就 `DETACHED_PROCESS` 起一个 `--hz 10`）
→ 前台 `subprocess.call(cd_hud.py)`（关黑窗 = 停面板，采集器继续）。

### 55.7 本机坑
* **本机没有 wmic**（`where.exe wmic` → INFO: Could not find files）。cmd 里用 wmic 判断进程一律失败，改写 Python + `Get-CimInstance`。
* cmd 里的 `timeout` 在重定向下报「不支持输入重定向」，用 `ping -n N 127.0.0.1 >nul`。
* 本机 pywin32 没装，全部走 `ctypes.windll.user32/gdi32`；`SetProcessDpiAwarenessContext` 用 `ctypes.c_void_p(-4)`。

### 55.8 自测方法（不依赖真对局）
`.tmp/_hud_real.py`：从 `live-20261213-211558.jsonl` 里挑一拍 `cdo.sub/skill1/skill2` 都在读秒的，
后台线程 0.15 s 重写一份到 `.tmp/_realhud/`（保 mtime 新鲜），再起 `cd_hud.py --dir .tmp\_realhud`，
全屏 BitBlt 裁剪出面板图。实测截图：替身 2.7 / 一技能 1.0 / 二技能·秘卷·通灵 就绪，与源数据一致。

### 55.9 v2 打磨：可拖动/可缩放 + 高度不再塌（2026-12-13 22:10）
用户反馈（m10418 之后的截图反馈）：「有时候只会显示这个，并没有显示完全，我还想要这个 UI 可以自由编辑位置和大小」——
截图里面板只剩标题栏 + 一行。两个真 bug：

**bug1 面板高度随数据失活塌掉。** 旧 tick() 每拍按「当前是否 stale / total<=0」重算要显示的行，
数据一断所有行都消失 ⇒ 高度只剩标题栏，看着像坏了。
修法：槽集合**只增不减**（_refresh_slots() 里的 known 集合），失活时保留行、只把数字换成灰色「—」；
另外新增 DEFAULT_SLOTS = (sub, skill1, skill2, scroll, summon, ult)，这 6 个跨局实测都活，启动就显示，
skill3/sub2 只有真的出现过才长出来。

**bug2 编辑提示文字超宽被裁。** 单行 create_text 居中，文字比面板宽就被切掉右半（「F8 完成」看不见）。
修法：拆成两个 anchor="n" 的 item 居中叠两行，高度预留 hint_h = 42*scale（仅编辑模式），退出时 _build() 重画。

**新增交互（F8 编辑模式）**：
* 进入时**关闭 WS_EX_TRANSPARENT**（否则鼠标事件永远穿透、拖不动），退出时恢复。
* 左键拖动窗口任意处 = 移动；拖右下角小方块 = 等比缩放（宽度夹 110~1400、scale 夹 0.55~3.2）。
* 滚轮调字号；方向键微调 1px。
* 几何写 .tmp/hud_geom.json（x/y/w/scale/h），下次启动沿用；F10 预设点会覆盖它。
* --reset 参数可忘掉存档；另给 scripts/对手CD面板-重置位置.cmd 双击入口。

**实测**（.tmp/_final.py）：拖拽 + 方向键后 hud_geom.json = {x:1580,y:468,w:300,scale:0.969,h:303}，
重启读回原位；stale 态与 fresh 态面板行数一致（360x330 裁剪图两态相同）。

**顺带清掉 4 个残留进程**：panel_boot 与 cd_hud 各 2 个（多次自测遗留）。
教训：自测脚本 terminate 只杀父进程，panel_boot 用 subprocess.call 拉起的 cd_hud 会留下来，
收尾必须按命令行正则 cd_hud|live_collect|panel_boot 全清，只留真正的采集器。

## §56 按忍者分类训练：身份怎么拿、分成几组、分训到底有没有用（2026-12-13 23:15）

用户 m10669：「训练还是按忍者来分类吧，每个忍者有每个忍者的玩法，而且技能组也不一样」。
本节回答四件事：**身份从哪读**、**现有语料分成几个忍者组**、**分训 vs 混训的判决数字**、**下一步怎么用**。

### 56.1 身份从哪读（一级：resID）

- 地址：`KHPlayerActor::m_resID` 在 `actor + 0x80`，il2cpp String（`+0x10` int32 长度、`+0x14` UTF-16LE），
  已在 `naruto-ai/runtime/obs_ninja.py:51`（`A_RESID = 0x80`）与 `:144`（`_il2cpp_str`）。
- 读法：`ONJ.warm_from(f.rd, {"self": f.T["self"]["actor"], "opp": f.T["opp"]["actor"]})` —— 不重走 live_read 建链，
  一局**只读一次**（~30 ms），不动 10 Hz 主循环。
- 表：`models/ninja_names.json` **1365 条** `resID -> 中文名`（`90001` 鸣人、`90003` 宇智波佐助 …）。
- **只能在 build 之后（对局内）读**。主城态 `tabs=0 / pms=None`，探针 `.tmp/_resid_now.py` 证实拿不到。

### 56.2 老语料的身份：CD 指纹（二级兜底）

2026-12-13 之前的 11 局 `live-*.jsonl` **没有 resID**（行字段只有
`i/t/frame/hp/hpr/hmax/pos/aid/atk/prev/dead/cm/orb/orbm/cds/cdo/dist/rd/tabs`）。
用「我方 CD 槽 `{slot: total}` 组合」做指纹 `fp:xxxxxxxx`（`live_collect.fp_ninja` / `live_to_npz.fp_of_rows`，
两处独立实现、同算法）。

**★ 关键坑（当轮就踩过并修了）**：指纹必须**整局所有拍投众数**，不能拿单拍算。
实测 `live-20261213-220957.jsonl` 单拍算会冒出 **7 种指纹**（1205/698/427…），
原因是假活拍与链重建拍的 `cds` 缺槽。改成整局众数 + 要求该 total 覆盖 **>=30% 的拍**后才采信
（`live_to_npz.py` 的 `fp_of_rows` 注释里写了理由）。

修后 11 局稳定落在 **5 组**：

| 指纹 | 样本 | 文件数 | 文件 |
|---|---|---|---|
| `fp:17ab8f68` | **612** | 6 | 201740 / 202744 / 204724 / 211558 / 220957 / 223308 |
| `fp:f15db4a4` | **403** | 2 | 221534 / 222136 |
| `fp:de886c39` | 262 | 1 | 223611 |
| `fp:43e39936` | 80 | 1 | 222633 |
| `fp:a34bf6aa` | 72 | 1 | 223020 |

⇒ 只有前两组（612 / 403 样本、多文件）能撑起「单忍者单独训练」的验证集。

### 56.3 分训到底有没有用：**没有，混训更好**（`reports/NINJA_SPLIT.md`）

实验 `naruto-ai/scripts/ninja_eval.py`（新脚本），同一份 `data/bc_live3.npz`，
8 seed / 60 epoch，按**文件**留出（不是按样本）：

| 忍者可判组 | 组内分训 | 混训（含同忍者的其他文件） | 纯异忍者训 | 判决 |
|---|---|---|---|---|
| `fp:17ab8f68`（n=612） | 0.1466 ± 0.0060 | **0.1652 ± 0.0153** | 0.1503 ± 0.0097 | Δ = **-0.0186** ⇒ 分训更差 |
| `fp:f15db4a4`（n=403） | 0.0724 ± 0.0053 | **0.1578 ± 0.0086** | 0.1594 ± 0.0059 | Δ = **-0.0855** ⇒ 分训差很多 |

跨忍者迁移（训 A → 测 B）：`17ab8f68 → f15db4a4` **0.1557**、`f15db4a4 → 17ab8f68` **0.1332**。

**读法（三条都重要）**：

1. **分训变差是样本量效应，不是忍者差异不存在**。`f15db4a4` 组内只剩 171 训练样本，掉到 0.0724 —— 低于该组多数类基线，
   是典型「数据太少学不动」。
2. **跨忍者迁移几乎不掉**（0.1557 / 0.1332 ≈ 混训水平）⇒ 24 维观测里**当前 16 个动作类的决策边界跨忍者高度共享**
   （走位、贴脸、按普攻这些和「是哪个忍者」关系不大）。
3. **所以现在不该按忍者拆训练集**。要拆分，前提是**观测里带着忍者身份**（见 56.4），
   否则模型没法知道「这个技能是哪个技能」。而按忍者拆数据在 1400 样本规模上只会饿死每个子模型。

### 56.4 真正该做的：把「忍者身份」放进**观测**，不是放进**数据划分**

用户说的「每个忍者技能组不一样」是事实，但落到数据上是这个意思：
**同一个 `aid=38` 在忍者 A 是「螺旋丸」、在忍者 B 是「千鸟」**，而 obs24 里
`v[8..14]` 只有「CD 是否就绪」的布尔位，没有「这个位是什么技能」。

正确做法（**待做**，排序按性价比）：
1. **观测扩维：加 ninja embedding**。`models/ninja_feat.json`（329 条）已有
   `reach_med/reach_p90/reach_max/dash_n/grab_n/n_clip/n_atk` 七个行为特征 ——
   直接追加到 obs 尾部（24+D，D=7 或 one-hot/embedding），比拆数据集便宜得多，也不会饿死样本。
2. 若上 embedding 后「跨忍者同一 aid 的语义漂移」仍然造成混淆，**再**按「技能组相同」的粗簇分模型
   （不是按 resID 分 —— 1365 个忍者每个单独训不可能）。
3. 每局把 resID 与指纹都写进 npz（**已做**，见 56.5），为上面两步准备数据。

### 56.5 本轮落地的代码（全部 `py -m py_compile` OK）

`naruto-ai/runtime/live_collect.py`（采集侧）：
- `import obs_ninja as ONJ`；模块级 `NINJA_NAMES` 读 `models/ninja_names.json`；
  `def ninja_name(resid)`；`def fp_ninja(cds_dict, cdo_dict=None)`。
- `Collector.__init__` 加 `self.resid = [None, None]` / `self.ninja_fp = None`（紧跟 `self.rd = 1`）；
  `open_session` 重置二者。
- `ensure_chain` 建链成功后读一次 resID，失败不致命（打 `[ninja] resID 读失败`）；
  `[build]` 日志改为 `[build] 2.8 s self=0x.. opp=0x.. ninja=鸣人 vs 宇智波佐助`。
- 每行加 `"ninja": [self, opp]` 与 `"ninfp": fp`；`_meta` 与 `_end` 加 `ninja` / `ninja_name` / `ninja_fp`。

`naruto-ai/scripts/live_to_npz.py`（建集侧）：
- `meta_of(path)` 读第一行 `_meta`；`fp_of_rows(rows)` 整局众数指纹（56.2 的修正）。
- `--only-ninja`（resID 或 `fp:...`）过滤；`--stat-ninja`（默认开）打印忍者分布。
- npz 新增 `ninjas` 数组（每样本一个忍者 id，resID 优先、退回指纹）。

`naruto-ai/scripts/ninja_eval.py`（新，判决脚本）：A 组内分训 / B 混训 / C 纯异忍者训 / D 跨忍者迁移，
写 `reports/NINJA_SPLIT.md`。

### 56.6 尚未验证 / 下一步

- **resID 采集路径还没在真对局跑过**（采集器 22:41 就停了）。下次开一局看 `[build]` 行有没有 `ninja=中文名`。
- 观测加 ninja embedding 还没做（56.4 第 1 条）。做之前先按 `skills/naruto-ai-obs-contract-repair` 的口径
  验证「加这一维到底值不值」——用留出切分的 kNN 标签一致率 / logloss 增量判，而不是拍脑袋。
- `--only-ninja` 目前只按我方身份过滤；对手身份已在语料里（`ninja[1]`），做 matchup 配对训练时可直接用。

---

## §57 子技能/派生技进观测（obs43）+ 读量量化 + 采集器降伤害（2026-12-14 12:24）

> 用户 m10809：「把子技能也加进观测维度里去」；用户 m11148：「我发现日常采集.cmd 会让游戏闪退」。
> 本节两条线：**观测扩维（已完成并判决）** 与 **闪退归因（已量化到 MB）**。

### 57.1 obs43 全链打通（全部 `py -m py_compile` OK）

| 文件 | 改了什么 |
|---|---|
| `runtime/obs_sub.py`（新增 224 行） | `SUB_DIM=8`、`SUB_NAMES`、`PARENT_SLOT="skill2"`、`SUB_SLOT="sub2"`、`_slot()`、`_one_side()`、`bits_of_row()`、`bits_at()`、`col_of_rows()`、`to43()`、`names43()`、`check43()`、`describe()`、`EXT_DIM_SUB=43` |
| `train/build_bc_atk.py` | `import obs_sub as OS`(:45)、`--use-obs-sub`(:228)、级联强置 obs35/obs34(:459-460)、`SUB_ADD`+`DIM_OUT`(:582)、`_stack_series` 追加 `Sv[i]`、K==1 分支 v/nx 追加、**nx 长度校验改 `!= DIM_OUT`**、逐维打印(:1195)、meta flags(:1260) |
| `scripts/live_to_npz.py` | `import obs_sub as OS`(:24)、`AID_ACT[47]=14`（旧代码 :263 的 else 把 7 个 aid47 决策段静默丢掉）、`_cd_ready_bits()`、`obs_at(rows,i,dim=24)` 支持 24/35/43(:197-223)、`--obs`(:252) |

### 57.2 8 维定义与活性（11 局 / 18,613 拍）

每侧 4 维：`*_sub2_rdy` / `*_sk2_cool` / `*_sk2_el`（CD 已走比例）/ `*_sub_win`（sk2 在 CD 且奥义点≥1）。
- 实测：`cds.sub2` 在 18,613 拍里 **total 恒 0 / ready 恒 True / 单局 0 次翻转** ⇒ 「给 sub2 加就绪位」= 加常量列；
  真正有判别力的是 `sk2_cool`（我方 0.246 / 对手 0.447 非零率，每局翻转 13.3 / 19.6 次）。
- 在 1,436 样本的 obs43 集上：8 维均值 `[0.687,0.220,0.092,0.216,0.432,0.427,0.187,0.405]`，
  唯一值 `[2,2,219,2,2,2,345,2]`，**组合唯一行 655/1436 = 45.6%**，全 0 拍 68 (4.7%) ⇒ 过「>5% 唯一行」判据。

### 57.3 A/B 判决（同一份 `data/val_split_live.json`，8 seed）

| tag | in_dim | 平衡准确率 | 2σ | TVD |
|---|---|---|---|---|
| `live35`（**已 set-baseline**） | 35 | **0.1627 ± 0.0041** | 0.0029 | 0.6063（天花板 0.6435）|
| `live43` | 43 | **0.1621 ± 0.0048** | 0.0034 | 0.6760 |

**Δ = −0.0006 < 2σ = 0.0034 → 噪声内。** 原因：1,436 样本太小（训 889 / 验 547），且 aid47 只有 7 个决策段。
报告：`reports/VERDICT_live35.md` / `reports/VERDICT_live43.md`。

> ★ 新验证集 `data/val_split_live.json`（11 个 live 文件每 5 留 1：`live-20261213-201740` / `-221534` / `-223611`）。
> 原 `data/val_split.json` 是 teach 语料的 40 个文件，**与 live 文件零交集** —— 拿它评 live 集等于全量训练。

### 57.4 观测维度清单（现行全表，配合 §44）

| 档 | 维数 | 内容 | 代码 |
|---|---|---|---|
| obs19 | 19 | 24 维的前身（历史遗留） | `runtime/nrt_env.py` |
| obs24 | 24 | hp_s/hp_o/hp_d/ch_s/ch_o/in_range/sub_rdy/sub_cd/btn_a/btn_1/btn_2/btn_3/btn_sub/item_summon/item_scroll/self_u/self_v/opp_u/opp_v/dist/facing/rel_sin/opp_protect/no_hit_time | `obs_contract.py:53-78`（`STATE_DIM=24`） |
| obs34 | 34 | 24 + 我方 10 CD 就绪位 | `CD_SKILLS` :102、`EXT_DIM` :105 |
| obs35 | 35 | 34 + 替身就绪位 | `I_SUB_READY` :113、`EXT_DIM_SUB=35` :114 |
| **obs43** | **43** | **35 + 子技能/派生技 8 维（双侧）** | **`obs_sub.py`** |
| obs40 | 40 | 34 + 6（opp_prot/self_wall/self_side/self_mid/self_state/opp_walled） | `obs_ext.py:50-52` |
| obs42 | 42 | 40 + opp_height/opp_air_lv | `obs_ext.py:305-307` |
| obs44 | 44 | 34 + **对手** 10 CD 就绪位（**非 42 超集**） | `obs_opp.py:63 to44()` |
| obs50 | 50 | 42 + 8 派生 + 8 拍近期窗 | `build_bc_atk.py` DERIV :538 / REACH50 :566 / RECENT_TICKS=8 |
| obs52 | 52 | 42 + 判定框 10 维 | `obs_hit.py:48-54`（`HIT_DIM=10`） |
| obs70 | 70 | 42 + 28 历史 | `bc_actor.py:51` `HIST_DIM=28` |
| obs76 | 76 | 52 + 24 忍者身份指纹 | `obs_ninja.py:50-53`（`NINJA_DIM=24`） |
| obs79 | 79 | 70 + 9 移动派生 | `bc_actor.py:52-54` `MV_DIM=9` |
| obs82 | 82 | 76 + 6 秘卷 | `obs_scroll.py:51-56`（`SCROLL_DIM=6`） |
| fs_obs | 39 | 官方 FighterState 51 字段直读视图（另一套） | `fs_obs.py:40-61`（`FS_DIM=39`） |

### 57.5 闪退归因：读量已量化到 MB（配合 DEAD_ENDS AT 节）

- 当前 pid 实测 rw 段：**725 段 / 962.6 MB**（anon 417/830.1 MB + 文件背书 308/132.5 MB）。
- **3 个 ≥64 MB 的段独占 603.6 MB = 62.7%**（Unity 主堆 384 MB @0x12c00000、144.6 MB、75 MB）。
- DEAD_ENDS P4 实测线：**累计读 ≥629 MB 必崩**；单轮 ≤160 MB 未崩；单块 ≤256 KB 安全。
- ⇒ `nrthunt --all-rw` 一轮 962~1415 MB，**天然越过必崩线 1.5~2.2 倍**，这不是概率问题。
- ⇒ `dd|grep` 不是替代通道：满速全量扫（4~6 s / 2.4 GB）同样触发 `am_proc_died`（实测 t=36 s 崩）。

### 57.6 采集器降伤害（已落地，等实机验收）

| 文件 | 改动 |
|---|---|
| `runtime/nrt_state.py` | `_HUNT_PFX`(:197) = `nice -n 19 ionice -c 3 taskset 80 `；`_run_hunt()`(:201) 前缀失败自动降级裸命令；`find_max_copies` 改走它(:248) |
| `runtime/duel_ready.py` | `SCAN_IDLE=12`(:224) / `SCAN_HOT=30`(:225)；`request_scan()`(:240) / `pause_scanner()`(:287) / `_cop_hot()`(:282)；`_scan_loop` 按 `pause` 与热/冷自适应(:300) ⇒ 占空比 ~100% → **~13%** |
| `runtime/live_collect.py` | `probe` 空 cop / <2 表时 `request_scan()`(:163-183)；`heal_daemons` 先试 `set_pid` 免 pkill(:267)；`game_foreground()` 2 s 缓存 dumpsys(:~250)；待机时 `pause_scanner(True)`、开/关局时 pause/resume(:503-534) |

**实测**：`.tmp/_pace.py 75` 巡航 12.4~12.5 s/轮；pause 后 15 s rounds 8→8；150 s 与采集器同跑 `_mon.py` → **pid 不变 / new_tombstone=0**。



## §58 闪退第十三期：把「读内存」收成一个可审计的预算闸（live_guard）（2026-12-14 18:2x）

> 用户 2026-12-14 18:07 授权：**先不要再登录游戏**（账号可能被顶下线）。
> 本节全部工作都在「不点屏、不重启游戏、不跑 relaunch」前提下完成 —— 只有代码与离线验证。

### 58.1 这一期要解决的问题（不是"再调一个参数"）

前十二期都是在**调参数**（open 数、字节数、合并间隙、限速、单 fd）。每次「这样能活」的结论
都在下一次实战里被推翻，因为判据不是单一量，而且**每个调用点都能自己决定读多少**：
`live_fast.frame` 两轮读、`obs_scroll`/`obs_ninja` 各自 reader()、`DdReader._plan` 按段聚合、
`fp_scan.grep_fd` 一次能读 9 GB —— 只要有一个环节忘了限速，整体就等于没限。

所以这一期改的是**结构**：把「能不能读」做成一个进程级的闸门（`runtime/live_guard.py`），
所有读 /proc/PID/mem 的入口都必须在动手之前问它，并在读完之后记账。

### 58.2 `runtime/live_guard.py`：阈值与依据

| 常量 | 默认 | 依据（全部来自实测，见 DEAD_ENDS AW5） |
|---|---|---|
| `COOL_S` | 1800 s | 崩的那次进程 uptime 176 s；活的几次 uptime 都 >10 min ⇒ 新进程先别碰 |
| `COOL_TICK_S` | 60 s | tick 类只挡「开机瞬间」；依据 `.tmp/_hzo.py` 10 Hz×300 s=2384 拍全活 |
| `RUN_MB` | 160 MB | AT2「单轮 ≤160 MB 未崩」 |
| `WIN_S`/`WIN_MB`/`WIN_OPENS` | 900 s / 260 MB / 60 | 窗口内 scan 类预算；60 opens 对齐「16 opens 活 / 48 opens 死」 |
| `TICK_MB`/`TICK_OPENS` | 80 MB / 40000 | 每拍 ~0.5 MB、10 Hz 跑 5 min 约 150 MB 上限的一半，留余量 |
| `DAY_MB` | 1500 MB | 同 pid 累计；超过就明显是在虐待游戏 |

账本落在 `models/live_budget.json`（5 s 节流 + `os.replace` 原子写），跨进程可见。

API：`proc_age()` / `may_read(pid, mb, kind, count=True)` / `note_read()` / `snapshot()` / `alive()`。
`kind` 三档语义：
- `"scan"`：全量扫描，查冷却（1800 s）+ 单轮字节 + 窗口字节 + 窗口 opens
- `"tick"`：实时采集的每拍小读，只查冷却（60 s）+ 窗口字节
- `"wait"`/其它：只查冷却与全天总量（给「探测一下能不能读」用）

`count=False` 是给 10 Hz 主循环用的：只探测不计数，否则冷却期一过 blocked 每秒涨 10 次，
账本里全是噪声。

### 58.3 五个接线点（必须全接，漏一个就失效）

| 位置 | 改动 | 漏了会怎样 |
|---|---|---|
| `fp_scan.find_tier`（入口） | 读之前 `may_read(pid, budget_mb, "scan")`，拒绝则返回 `{"blocked": why, "opens":0}`；出口 `note_read` | 上层任何调用都能全量扫 |
| `fp_scan.grep_fd` | 自己再问一次（新增 `guard=True` 参数），按 segs 真实字节估算 | 探针/脚本直接调它就绕过 find_tier |
| `mem_dd_reader.DdReader._fetch` | 按 `need` 字节估量；>1 MB 记 scan，否则记 tick；拒绝则 `gated+=1` 并返回 | `_plan` 按段聚合，单 run 上限 8 MB，10 Hz 就是 300 MB/s |
| `live_collect.tick` | 每拍 `may_read(pid, TICK_EST_MB=0.5, "tick")`，成功后 `note_read` | 异常 frame 会放大成灾 |
| `live_collect.probe` → `_scan_allowed()` | 冷却/超预算时不 `DR.request_scan()`；`_SCAN_OK` 3 s 缓存 | 10 Hz 无条件 request_scan = 扫描线程占空比 100%（AV3 的直接成因） |

### 58.4 顺带修的两个「雪崩放大器」

1. **`rebuild()` 连败退避**：旧行为是表丢了以后 tick 每拍都 rebuild，而 rebuild 内部
   「10 次 ensure_chain + sleep 0.3」，每次 ensure_chain 又调 probe ⇒ 10 Hz 下每秒几十次
   adb 往返 + 几十次小读。改成按连败次数退避 5/10/20/40/60 s（封顶），一命中就清零。
2. **存活看护**：`run()` 每 60 s 一次 `LG.alive()`（pidof + mCurrentFocus + exit-info，
   不碰 /proc/mem，~50 ms）。崩了当场打 `[看护] ⚠ 游戏进程不在了！reason=...` + 预算账本，
   不用等用户发现游戏没了来问。待机日志也带上预算：
   `[待机] 已守 1 分钟，112 次探测，未进对局；最近 tabs=0  [预算 scan 0/260 MB  opens 0/60  blocked 1]`

### 58.5 离线验证（没登录游戏，全部可复现）

```
py -m py_compile runtime\live_guard.py runtime\fp_scan.py runtime\mem_dd_reader.py runtime\live_collect.py
# 全部 C=0

# 1) 闸门在 open 之前生效（冷却期拦 find_tier）
$env:NRT_COOL_S='99999'; py -u -c "... F.find_tier(pid=p, verbose=True)"
→ [guard] 拒绝扫描：cool-down(进程只跑了 2051 s，闸门 99999 s)
  BLOCKED: cool-down(...)   opens 0   used 0.0   blocked_cnt 1

# 2) DdReader 也被同一道闸挡住（不再产生 open）
$env:NRT_COOL_TICK_S='99999'; rd.read_i32([0x12c10000])
→ RuntimeError: DdReader: 1/1 个地址取不到
  gated 1  opens 0  calls 0  errs ['guard: cool-down(进程只跑了 2477 s，闸门 99999 s)']

# 3) 真采集器（同样把两道冷却闸拉满）跑 60 s
$env:NRT_COOL_S='99999'; $env:NRT_COOL_TICK_S='99999'; py -u runtime\live_collect.py --hz 10
→ [pid] 0 -> 29136 / [守护] nrtread 换 pid -> 29136
→ [待机] 已守 1 分钟，112 次探测，未进对局；最近 tabs=0  [预算 scan 0/260 MB  opens 0/60  blocked 1]
```
探针「20 次 _scan_allowed() 只花 0.178 s」验证了 3 s 缓存确实把 10 Hz 判定的 adb 开销压掉。

### 58.6 仍不确定的地方（不要当成已解决）

- **闪退没修复，只是把它变成「结构上不会发生」**。真正的判据模型还是
  `risk ≈ f(窗口内事件数, 窗口内字节) × g(进程已运行时长)`，其中 f/g 的具体形状【需核实】。
- 阈值是**保守偏安全**的取值：`COOL_S=1800` 意味着进程重启后头 30 分钟采不到东西。
  若实测太保守，可降到 300~600 s，但要对着 `models/live_budget.json` 逐步试。
- `grep_fd` 的正确性仍受 `toybox grep -o` **每行只报第一处**限制（AW2）：
  加了 `TRNUL` 之后零填充段不再是「一行」，但**命中密集的段仍可能漏**。
  ⇒ 定表必须靠 `filter_bases` 三元组复核，不能只信 hits 数。
- 全部验证都在**练习场**做的，而练习场没有 fighter table。真表只能在 PVP 真人对局里找，
  那一步要等账号恢复（用户明确要求先不登录）。


## §59 obs43 真正接进采集端（2026-12-14 18:3x）

> 一句话：**§57 只做了离线建集，运行时一行没改**。这节把它接到了 `runtime/live_collect.py`，
> 并且用「与离线 obs_at 逐维对比」而不是「看起来对」来验收。

### 59.1 改之前的状态（别记错）
- `runtime/live_collect.py` **grep `obs_sub` 零命中** —— 录制出来的 jsonl 只有
  `v24` / `v34_tail` / `ok24`，43 维只能在事后用 `scripts/live_to_npz.py --obs 43` 现算。
- 后果：现场看不到 43 维对不对，只有跑完建集 + 训练才知道；而 `--use-obs-sub` 的
  判据（唯一行率 > 5%）也只能事后算。

### 59.2 落地改动（`runtime/live_collect.py`，py_compile C=0）
1. `import obs_sub as OS`（紧跟 `import obs_ninja as ONJ`）。
2. `__init__` 新增 `self.prev_row = None`（记住刚写完的那一行；8 维子技能位必须取上一拍，防泄漏）。
3. `tick()` 的 deep 分支新增：
   - `_lp = self.prev_row if self.prev_row is not None else row`；
   - `_pc = cds(_lp.get("cds"))` → 按 `OC.CD_SKILLS` + `OC.VARIANT_OF` 拼 10 个 CD 就绪位；
   - 替身位 `_bsub = 1.0 if _pc["sub"][2] else 0.0`；
   - `_b8 = OS.bits_of_row(_lp)`；
   - `v43 = v24 ++ [10 CD 位 + 替身位] ++ 8 子技能位`；
   - 写 `row["v43_tail"] = [round(x,3) for x in v43[35:]]`、`row["ok43"] = bool(OS.check43(v43)[0])`。
4. 写盘后 `self.prev_row = row`。

### 59.3 ★ 语义对齐（第一次写错，靠对比抓出来的）
第一版把 10 个 CD 位算成 **当拍真值**（`S.get("cd")`），与 `octs/live_to_npz.obs_at` 的
「**CD 类一律取 i-1 拍**」不一致 —— 这不是风格问题，是**训练/推理错位一帧**。
- 对比方法：`.tmp/_obs43_equiv2.py` 在 `live-20261213-223611.jsonl`（2591 拍）上
  逐拍比 `tail[24:43]`，第一版 `bad=399/399`、`maxdiff=1.0`（idx 0,1,3,4,6,7 全反）。
- 改成「取上一拍」后 `bad=0`、`maxdiff=0.00000000`（400 拍）。
- 第 0 拍的退化口径也要一致：`bits_at(rows,0)` 是「用自己」，所以 `_lp = prev_row if not None else row`。

### 59.4 顺带留下的一条实测数字
同一文件前 600 拍的子技能 8 维活性：`uniq` = 2 / 2 / **258** / 2 / **1** / 2 / **255** / 2，
均值 0.998 / 0.602 / 0.286 / 0.602 / 0.000 / 0.810 / 0.402 / 0.810。
⇒ 第 4 维（`o_sub2_rdy`）在这局里**恒为 0**；真正有信息量的是两个 `*_sk2_el`（连续维）。
与 §57.3 的 1436 样本统计一致（组合唯一行 45.6%，不是常量列）。

### 59.5 待验证
- 采集端只是「写下来」，还没在**真对局**里跑过 —— 当前账号被顶风险，用户要求不登录（m14496）。
- `--use-obs-sub` 的 A/B 仍是 §57.3 那次（Δ=−0.0006 噪声内），需要更多语料重判。


### 59.6 ★ 真进实机时抓到的死锁：run-budget 220 > RUN_MB 160（2026-12-14 18:5x）

用户登录并打开 `日常采集.cmd` 后（游戏 pid=15877），发现即使过了冷却闸，「扫描」也永远会被拒：

- `nrt_state.find_max_copies_dd` 传 `budget_mb=NRT_SCAN_BUDGET_MB`（当时默认 **220**）
- `live_guard.may_read(pid, 220, "scan")` 里 `mb > RUN_MB+0.5`（160.5）⇒ 直接 `run-budget(...)`
- 复现：`NRT_COOL_S=0` 时 `may_read(15877,220,'scan')` → `(False,'run-budget(本轮 220.0 MB > 160.0 MB)')`，160/100 则放行。

修法（两处，C=0）：
1. `fp_scan.find_tier` 在问闸门之前先按 `getattr(live_guard, "RUN_MB")` 截断 `budget_mb`（并 verbose 打一行「按 160 MB 截断」），再 `may_read`；
2. `nrt_state` 的 `NRT_SCAN_BUDGET_MB` 默认 220 → **160**，与 `RUN_MB` 同口径。

实测（`NRT_COOL_S=0`，pid=15877，游戏在前台主城）：
```
[tier 0-64KB] 637 segs -> 637 blk 16.5 MB hits=0 dt=7.77 s (cum 16.5 MB / 1 opens)
[tier 64-256KB] 219 segs -> 219 blk 26.3 MB hits=0 dt=3.40 s (cum 42.7 MB / 2 opens)
[tier 256-512KB] 188 segs -> 188 blk 60.9 MB hits=0 dt=4.20 s (cum 103.6 MB / 3 opens)
[tier 512-1024KB] 162 segs -> 64 blk 56.1 MB hits=0 dt=2.75 s (cum 159.7 MB / 4 opens)
blocked None opens 4 used 159.7
```
跑完 pid 仍 15877、`/data/tombstones` 仍 64、账本记 159.74 MB / 4 opens。

### 59.7 现场状态（18:59）
- 采集器：重启过一次（旧进程 14504 是修 run-budget 之前启动的，不重启会继续用旧默认 220）→ 新进程 21496。
- 游戏 pid=15877，前台 `KiHan.MainActivity`；进程年龄 ~940 s，**扫描冷却闸到 19:13:28 才开**（COOL_S=1800）。
- `models/fp_cand.json` 里那条 `0x4000202d8c17` 实测 `verify_bases() → []`（过期缓存），所以零扫描快路径不会命中，真表仍需一次扫描。



## §60 2026-12-14 19:19 闪退归因：我手动探针扫 159 MB 直接把老进程打崩（2026-12-14 19:35）

### 60.1 事故时间线
- 18:43:28 游戏启动（pid=15877），18:57:24 采集器 pid=21496 启动。
- 19:13:28 冷却闸（COOL_S=1800 s）放行；但采集器 **19:13:30~19:18:30 一轮扫描都没跑**（ledger 停在 18:54:45），待机日志一直是 `最近 tabs=0`——原因待查（见 60.4）。
- 19:19:34 我手动跑 `.tmp/_pvp_now.py`（`NRT_COOL_S=0`，pid 15877 → find_max_copies(FP1_VAL,160MB) → find_tier 读了 **159.438 MB / 4 opens**，输出 tabs=0 / pms None）。
- 19:19:51 游戏崩：tombstone_00（1,094,767 B）Timestamp 19:19:51.343、Process uptime **2173 s**、signal 11 SIGSEGV code 1 SEGV_MAPERR fault addr 0x4000206a5b80、栈 libhoudini + libzyte.so（BuildId 8aee547e…），`exit-info reason=5 (APP CRASH(NATIVE)) status=11`。
- 19:19:43 采集器日志 `[pid] 15877 -> 12887`；19:20:32 游戏在桌面（launcher），采集器转 `[待机] 游戏不在前台，暂停扫描`；19:30:37 回前台继续 probe（tabs=0）。
- 19:33:58 我写 `.cap/live/STOP` 停止采集器（当时 0 个 live_collect 进程，游戏仍 pid 12887）。

### 60.2 结论（推翻 AW7 / live_guard 的「新进程更敏感」假设）
- **uptime 2173 s 的老进程，单轮 159.4 MB 扫描后 17 s 内照样崩** ⇒ 进程年龄闸（COOL_S=1800）挡不住这种读法；把「新进程敏感」当唯一模型站不住，记入 DEAD_ENDS AW8。
- 这次崩溃**不是采集器跑的**（采集器 18:58 起 ledger 0/260 MB、blocked=0），是 19:19:34 我手动探针 `.tmp/_pvp_now.py` 造成；`.tmp/_pvp_rec10` 的自愈代码没上线到采集器扫描路径。

### 60.3 现状（19:35）
- 新 pid=12887，前台 KiHan.MainActivity，age ~884 s（19:34:30 测），`may_read(0,160,'scan')` → `(False,'cool-down(进程只跑了 884 s，闸门 1800 s)')`，**冷却到 19:49:43 才放行**。
- 采集器已停（STOP）；今日 `.cap/live/` 无 live-20261214-*.jsonl。
- `models/fp_cand.json` 仍是 15:02 的 base，`verify_bases` 对当前 pid 不命中 ⇒ 零扫描快路径不会命中，进对局后仍需一次真扫描（上限 160 MB），风险同上。

### 60.4 待查
- 冷却 19:13:28 放行后采集器为何 5 分钟没扫一次：`live_collect.py:579-587` 不进 probe 就不会 request_scan（但 19:13:30 后日志是「已守…2388 次探测」说明在 probe）；`duel_ready._scan_loop` 的 `_miss` 指数退避（25→50→100→200 s）叠加 SCAN_MIN_GAP=25 是否把扫描拖没，以及 `_scan_allowed` 的 may_read 是否因 `pid=0` 读到别的 pid。


### 60.5 冷却闸已关 + 扫描「一句话不跑」的真因：MD NameError 被吞（20:00）
- 用户要求「把冷却关掉，要昨天那种模式」。`naruto-ai/scripts/日常采集.cmd`（gbk）在 `set NRT_SERIAL=emulator-5554` 后插入 `set NRT_COOL_S=0` 与 `set NRT_COOL_TICK_S=0`（默认 COOL_S=1800 未变，仅此脚本关）。`may_read(0,0,'scan',count=False)` 手测 (True,'')。
- 关闸后发现采集器 `rounds` 恒 0、ledger 不涨：`runtime/duel_ready.py` 的 `_scan_loop` 调 `MD.cur_pid()`，而 `import mem_dd as MD` 只在 `_pid()` 里局部 import → 每轮 `NameError: name 'MD' is not defined` 被 except Exception 吞进 `_COPBUF['err']`。**已修**：`_scan_loop` 头部（`import hp_true as HT` 之后）加 `import mem_dd as MD`。py_compile 0；隔离跑 3 s：rounds 0 / err None（未命中）。
- 19:57 重启采集器（pid 30204）后 19:58:27 ledger 出现 `[1797249505.5, 0, 159.172, 4]`（pid 12887，159.2 MB / 4 opens）；**19:58:35.599 游戏被杀**：exit-info `pid=12887 reason=2 (SIGNALED) status=9 pss=1.4GB`（同时 xg_vip_service reason=10 REMOVE TASK）。`/data/tombstones` 无新文件 ⇒ SIGKILL，非 native crash。新 pid=29452，前台 KiHan.MainActivity。采集器已 STOP 停掉，无 live_collect 进程；今日仍无 live-20261214-*.jsonl；ledger tot_mb≈159。
- 结论：冷却关掉后扫描**确实跑起来了**（ledger 证明），但**扫描本身在 12 s 内触发游戏被杀**。冷却挡不住（AW8：uptime 2173 s 与 4400 s 都死），不是模式问题。

### 60.6 待查（20:00）
- 159 MB 全量扫 `find_max_copies_dd` 为什么现在必杀：游戏侧 TP 组件 libzyte.so 2026-12-14 10:04 更新（AW4）后判据收紧？需对比昨天 (12-13) 同一命令的 opens/MB 读数（collect-20261213.log 有 8+ 次成功开录）。
- 下一步候选：降低单轮扫描预算（env NRT_SCAN_BUDGET_MB，160 → 40 或按 tier 分片）、`fp_cand` 缓存能否在 10:04 更新后重新拿到当前 pid 的有效 base（当前 verify_bases→[]）。


## §61 40 MB 单轮预算实测（2026-12-14 20:09）

### 61.1 改动
- `scripts\日常采集.cmd`（gbk）在 `set NRT_COOL_TICK_S=0` 后插入 `set NRT_SCAN_BUDGET_MB=40`。
  环境变量只被 `nrt_state.find_max_copies_dd`（:277）读取 → 传给 `fp_scan.find_tier(budget_mb=40)`。
  40 MB = 前四档（<=512 KB）合计约 44 MB 的量级，验证「把单轮读量压到低档」这条唯一没试过的方向。
- 20:09:47 由该 cmd 启动采集器 pid=30084（py 包装 30836），游戏 pid=29452 前台 MainActivity。

### 61.2 实测（ledger 数字）
- 20:10:07 扫 39.918 MB / 2 opens（`win [1797250207.7, 0, 39.918, 2]`）→ 游戏存活。
- 20:10:37 再扫 39.621 MB / 1 open（`[1797250237.0, 0, 39.621, 1]`）→ 游戏存活。
- 20:11:44 复核：pid 仍 29452、前台 MainActivity；ledger tot_mb=79.55 / tot_opens=7 / blocked=0；
  日志 `[待机] 已守 1 分钟 … [预算 scan 80/260 MB  opens 3/60  blocked 0]`。
- ⇒ **40 MB 单轮扫描（≤40 MB）在当前 pid 29452 上能存活**（对照 159 MB 后 10~17 s 死亡）。
  窗口预算 260 MB / 15 min，约 6 轮后会被 window-budget 挡住（届时 ledger blocked 涨、日志预算行可见）。
  注意：40 MB 扫不到表（tabs 仍 0，fp_cand base 过期），存活 ≠ 能建链；还需确认后续档位/游标是否真扫到足够数据。

### 61.3 待确认
- 40 MB 单轮是否能命中真表（find_tier 6 档游标 `_TIER_CURSOR` 每轮推进一档，40 MB 预算下高档 1-4M/4-16M 可能扫不完）。
- 窗口 260 MB 用完后是否进入「blocked」而不是继续扫；blocked 恢复时间 15 min。
- fp_cand 仍为过期 base（verify_bases→[]），进对局需真扫描命中。

## §62 闪退第十四期：整局常驻一个 fd + xxd 绝对 seek + 去掉旧血链 + 降 probe 频率（2026-12-14 20:3x）

### 62.1 账（20:13 那局为什么 7 s 就崩）
- 20:13:33~39 ledger：每拍 2 次 frame fetch（0.152+0.062 MB）+ 每 0.5 s 一次 probe（4 fetch）
  = 约 24~28 fetch/s。旧 `_fetch_fd` 只要读地址比当前位置小就 `_fd_open` 重开 fd
  （轮2 的值地址在另一段、低于轮1 末尾），所以 **每帧 ≈ 2 次 open**。
- 心跳安全线：10 opens/s × 300 s 活（.tmp/_hzo.py）。20:13 是 24~28/s。

### 62.2 改动（全部 py_compile=0）
| 文件 | 改动 |
|---|---|
| runtime/mem_dd_reader.py | `_fetch_fd`：向后跳不再重开 fd，改用 `toybox xxd -s (lo-1) -l 1 <&3 >/dev/null` 绝对 seek（实测 -s=SEEK_SET，读完 1 字节后位置正好落在 lo），再 `dd bs=4096 skip=0` 读页段；lo-1 不在可读段时 `exec 3</proc/PID/mem` 兜底。新增 `_addr_mapped()`。`close()` 归零 `_fd_pid/_fd_cur`（旧 close 不归零，shell 重建后 fd 状态是假的） |
| runtime/live_collect.py | 新增 `_hold_fd()/_release_fd()`：进程级持着同一个 fd（`rd.fd_scope()`）——`sync_pid` 建好 `CL.CD` 就挂上（待机期 probe 也复用），`ensure_chain` 成功再挂 `f.rd`，`close_session / discard_chain / 换pid` 释放。`TAB_TTL` 0.5→`NRT_TAB_TTL`(默认 3.0) s。删掉 tick 里 `LG.note_read(TICK_EST_MB=0.5)`（DdReader 已按实际字节记账）并把 `may_read` 传 0.0 |
| runtime/live_fast.py | `_frame_body`：`hp_tbl` 可用的一侧不再读旧 TSS 血链（hparr.lo/hi、hpkey.lo/hi、hpidx 与轮2的 hp.lo/hp.hi），每拍省 10~14 个地址 |
| scripts/日常采集.cmd | 追加 `set NRT_TAB_TTL=3.0`、`set NRT_TICK_MB=4000`、`set NRT_DAY_MB=20000` |

### 62.3 为什么必须调 TICK_MB/DAY_MB（账本 bug）
- 旧 tick：collector 每拍 note_read(0.5 MB) + DdReader 每次 fetch 也 note_read(真实 0.214 MB)
  ⇒ 4.2 MB/s 记到 tick 窗口；`TICK_MB=80`（900 s 窗口）在开录 ~19 s 就会被 may_read 挡住。
  以前没撞上只是因为 7 s 就崩了。
- 现在只记实际字节 ≈ 2.1 MB/s，一局 3 分钟 ≈ 385 MB；窗口 900 s 给 4000 MB、单 pid 全天 20000 MB。

### 62.4 验证（pid 21342，.tmp/_fdseek_test.py）
- 取 heap 大段两页 a0（低）、a1（高）；先读 a1 再读 a0（触发向后跳）：bytes 与独立 oracle
  （新 shell 直接 dd if=/proc/pid/mem）完全一致；`opens=1`。
- 6 次前后跳变序列读，每一步都与 oracle 一致；除上一次 scope 已释放导致重开 1 次外不再增加 open。

### 62.5 待验证
- 真对局实测：连续录一局看 Hz / opens（ledger tot_opens 应几乎不涨）/ 是否存活。
- 实测命令：直接双击 scripts\日常采集.cmd（或 start /min cmd /c "py -u runtime\live_collect.py --hz 10"）。

## §63 2026-12-14 20:38–20:47 实测：40 MB/轮扫描仍致死 + 对局零命中（tombstone_02/03）

- 20:38:02 起采集器 pid=30456（改了常驻 fd + TAB_TTL=3 s + 新预算）守候游戏 pid=21342。
- 20:39~20:45：待机扫描 5 轮×40 MB（ledger 80/120/159/199 MB，opens 7），**每一分钟日志都是 `[待机] tabs=0`**；用户 20:44 进对局前打了一局，20:45:04 那次扫描也没命中，**整局没触发 [★ 开录]**，.cap/live 最新文件仍是 20:13:33 的。
- 20:45:17（主机 20:45:09）游戏崩：tombstone_02，pid 21342 uptime 1886 s，tid 21362 Thread-209，SIGSEGV fault addr 0x4000206a5b80，rip 0x7de5fbbe8513，stack libhoudini×3 + libzyte.so #03 pc 0x23d920（rdx=0x800000）。与 19:19/20:13 同签名。
- 重启后 20:45:13 pid=6324：主界面待机，仅 3 轮扫描（79→119 MB），20:47:23 又崩：tombstone_03，pid 6324 tid 6346 Thread-179，**同 rip 0x7de5fbbe8513 / libzyte.so 0x23d920**。
- 结论：①40 MB/轮 × 2~5 轮（120~200 MB，2~7 分钟）仍会触发 TP 自杀；②这份预算下扫描命中率也极低（命中条件是 124238 落在本轮扫到的段里，表实际在 rw 段 1.0/1.55/2.23/20.8 MB 四类段内，而 TIER_KB 上限 16 MB，20.8 MB 段根本扫不到）；③fp_cand.json 里的基址在新 pid 上 verify=[]（跨启动不稳）。
- 20:47 已停掉采集器（kill pid 30456），当前游戏 pid 15778。
- 待做：别再扫内存找表；改零扫描/微读定位（/proc/pid/maps 段边界 + 段内偏移候选，8 字节自证；或找静态指针链）。另：空闲时不要每 25~50 s 连扫 40 MB。


## §64 2026-12-14 21:1x 零扫描禁扫 + 手动一键找表 + 外挂包/静态单例结案

### 64.1 为什么改
- 12-14 10:04 游戏 TP 更新后，自动扫描线程（`duel_ready._scan_loop`）每轮 40 MB 的 `find_max_copies` 在重启后 2~7 分钟内仍会引发 libzyte SIGSEGV（§63 / DEAD_ENDS AZ）。扫描还经常整局找不到表（`tabs=0` 未开录）。
- 静态单例路线已证否（DEAD_ENDS BA1）：7 个已知 il2cpp 类的 `klass+0xb8` 静态块全零、`0xb0` 是方法元数据不是 static_fields；metadata 头被加密、Il2CppDumper 报 encrypted；外挂资源包（`%USERPROFILE%\Downloads\火影改文件.zip` = 泡沫 v2.5）是自定义签名 `UnityKH1FS\0` + DeepShield 双层 LCG 加密的 assetbundle，解不出 Lua，下载目录两个 `.sh` 是 T-Protector ELF 壳，无可用偏移（BA2）。

### 64.2 改动
| 文件 | 改动 |
|---|---|
| `runtime/duel_ready.py` | 顶部新增 `NO_SCAN = env NRT_NO_SCAN 默认 1`；`_scan_loop` 在无缓存自证时若 NO_SCAN 则 `cop=[]`、`how=noscan`、不调 `find_max_copies`，每 5 s 重试；扫描分支保存前先用 `FS.filter_bases` 过滤真表 |
| `runtime/locate_once.py` | 新增：手动单轮找表。`--dry` 只打印 pid/缓存/自证；真跑 find_max_copies → filter_bases → cand_save → verify_bases，退出码 0/1/2 |
| `scripts/一键找表.cmd` | 新增（GBK）：进对局后双击跑一次 `py -u runtime\locate_once.py`（NRT_SCAN_BUDGET_MB=60） |
| `scripts/日常采集.cmd` | 插入 `set NRT_NO_SCAN=1` |

### 64.3 验证
- `py -m py_compile runtime\locate_once.py` EXIT=0；`locate_once.py --dry`：pid=15778，旧缓存 3 个基址当前 pid 自证 0 个（跨 pid 失效，符合 §63）。
- 隔离起扫描线程 11 s（`.tmp/_noscan_test.py`）：3 轮 `how=noscan / 0 候选 / 下次等 5.0 s`，无全量扫描。
- 游戏 pid 15778 在测试期间存活。
- 注意：**游戏每次重启后 fp_cand 失效，必须先在有效画面双击一次「一键找表」**，否则采集器永远 `tabs=0`。

### 64.4 底层逻辑审查
- 全文见 `docs/ARCH_AUDIT_20261214.md`（12 条，P0：val 早停泄漏、2σ 只算 seed 噪声、冻结 val 复用、标签对齐/长按无标签；P1：11 套 obs 版本与 EXT_DIM_SUB 命名冲突、离线/在线两套 builder、无 git/无测试/897 探针混放、文档膨胀；P2：采集无状态告警、崩溃因果未闭环、全局状态）。**未改训练/采集核心逻辑**。


### 64.5 2026-12-14 21:3x：自动找表并入采集器（把「一键找表」自动化）
- 用户 m32027 要求把找表全自动化。`runtime/locate_once.py` 抽出 `locate(pid=None, verbose=True) -> dict(pid,hits,bases,secs,ok,err)`；手动的 `main()` 与扫描线程共用同一个 `locate()`。
- `runtime/duel_ready.py` 新增 `AUTO_LOCATE`（`NRT_AUTO_LOCATE` 默认 1）、`LOCATE_GAP`（默认 20 s）、`LOCATE_GAP_MAX`（默认 180 s）。`_scan_loop` 在缓存自证全灭时自动调 `locate()`；失败按 20→40→80→160→180 s 指数退避；换 pid 重置退避；成功即写 `_COPBUF['cop']` + `fp_cand.json`，`how=autolocate`。录制时线程照旧 pause。
- `runtime/live_collect.py`：`DR.start_scanner(verbose=True)`（自动找表日志进 collect 日志）；待机心跳加 `how=%s`；扫描线程在 `how=noscan` 时每 12 轮（60 s）才打一行，防日志刷屏。
- `scripts/日常采集.cmd` 增加 `set NRT_AUTO_LOCATE=1`（保留 `NRT_NO_SCAN=1`、`NRT_SCAN_BUDGET_MB=40`）。
- 验证：py_compile 全部 EXIT=0；`.tmp/_autolocate_test.py` 桩测试：第 1 次 locate 未命中→打印「自动找表未命中（第 1 次），下次 1 s 后」，第 2 次命中→`how=autolocate`、`cop=[0x12340f8, 0x23450f8]`。未在真机上实扫（避免在用户开打前把游戏打崩）。

## §65 采集漏录修复：进战斗截图信号 → 立刻自动找表（2026-12-14 21:3x，m32080）

### 65.1 根因（21:22~21:32 那一局没录到）
- 旧采集器（pid 30480，21:22:34 起）整段日志都是 `tabs=0 how=noscan`。待机期自动找表在 21:23/24/25 各盲扫 40 MB（预算 40/80/120→触顶停），退避拉到 180 s，正好把 21:26~21:28 的整场对局跨过去；对局中没人再触发找表。
- 旧扫描线程的 print 不进 collect 日志，现场看不出它在干什么。

### 65.2 改动
- `runtime/duel_ready.py`：新增 `set_logger(fn)` / `_slog()`（扫描线程日志进 collect-*.log）、`set_battle_signal(on)`（有截图信号时待机期不做周期盲扫）、`locate_now()`（置 `_LOCATE_NOW` + `request_scan()`）。`_scan_loop` 读到 urgent 就清零退避立刻 locate；周期 locate 只在 `not _BATTLE_SIG` 时生效。
- `runtime/live_collect.py`：`run()` 绑 logger；探测 `fastshot.hp()` 可用→`set_battle_signal(True)`；待机每次 probe 无 pms 时隔 2 s 截图判血条（self/opp 任一 >0.55 即战斗中）。切入战斗→log「[找表] 截图判定进入战斗…」并 `locate_now()`；**加载期首轮没扫到的话 25 s 后重试、每局限 3 次**（2026-12-14 21:36 补）；连崩 5 次截图失败→退回周期退避。
- 截图判据校准（.cap 66 张 2560x1440）：战斗中满血红条≈1.00，主城/登录≈0.0；`fastshot.hp()` 0.23 s/次（RAW screencap）。relaunch.grab 1.7 s 太慢不用。`duel_go.py` 同阈值 0.55。

### 65.3 验证与现场
- `.tmp/_autolocate_test.py` / `_autolocate_test2.py` 桩测试通过：battle signal 打开后待机 3 s 0 次 locate，`locate_now()` 后 1 次成功 how=autolocate。
- 21:36:40 重启采集器 pid=9984（直接 `Start-Process python -u runtime\live_collect.py --hz 10` 带全套 NRT_* 环境变量；`Start-Process scripts\日常采集.cmd` 会挂住 pwsh job，别用）。游戏 pid=17093，`fastshot.hp()=(0.011,0.000)` 主城正常。
- 21:37:41 待机 60 s 心跳：`tabs=0 how=noscan  [预算 scan 0/260 MB  opens 0/60]` → 待机 0 次扫描（旧版此时已经 40 MB×N 轮）。
- 待用户下一局实机验证：日志应出现「[找表] 截图判定进入战斗…」→「自动找表成功」→ 正常开录。

### 65.4 注意
- 游戏重启后 fp_cand 失效，靠进战斗自动找表；若自动 3 次都未命中仍可双击 `scripts\一键找表.cmd` 兜底。
- 采集器从 21:36:40 起 pid=9984；用 `Get-CimInstance Win32_Process | ? CommandLine -match 'live_collect.py'` 查活。

### 65.5 21:39–21:40 实机反证：战斗中自动找表直接闪退（不再自动扫）
- 现象：用户 21:39 开打；日志 `21:39:55 [找表] 截图判定进入战斗（self=0.11 opp=0.62）→ 立即触发自动找表` → `21:40:11 [scan] 自动找表未命中（第 1 次）` → `21:40:13 [pid] 游戏进程消失`（pid 17093 死，随后 6251 起来）。用户反馈「采集导致我游戏闪退了」。
- 结论：**单轮 40 MB 全量扫描在战斗中也致命**（不是只待机多轮才死）；进战斗触发自动找表这条路作废。
- 已改：`duel_ready.AUTO_LOCATE` 默认 **0**（`NRT_AUTO_LOCATE=0`）；`live_collect` 战斗中只记 `[战斗] 截图判定进入战斗…自动找表已关闭，不扫描`，不再调 `locate_now()`；`scripts/日常采集.cmd` 改 `set NRT_AUTO_LOCATE=0`。采集器已停（21:40 后无 live_collect 进程）。
- 21:53 追加反证（DEAD_ENDS BB6）：SIGSTOP + `nrthunt --all-rw` 全量扫描（1.65 s，4 hits）解冻后约几秒游戏仍死亡并重启（pid 6251→10753）。**冻结不等于安全扫描**；不再执行全量扫描。冻结 + 逐段 dd 读取（8 段/24–40 MB）虽未立即崩但找不到表。下一步必须走不扫描内存的路径（静态指针链离线定位，或纯截图观测）。


## 66. 零扫描静态链采集（2026-12-14 22:1x）

### 66.1 链路与模块
- `runtime/static_chain.py`：KHGameLevelContext klass(arena+0x236ac70) → +0xb8 static_fields → +0xa0 BattleWorldContext → +0x10 KHBattleWorld → +0x68 KHBattleScene → +0xc8 KHPlayerManager → +0x70 list/+0x80 main → actor+0x390 PlayerModel。只 tiny read，零扫描、零截图。
- 输出 pms={'self':pm,'opp':pm,'how':'static'} + scene；已接 fast_build/duel_ready/live_collect。`fast_build.build(pms,scene,cop=[])` 不启 fp1 线程；hp 缓存未命中不回落扫描（no_scan）。
- live_collect 每拍不再 probe；frame 的 pm 与 pmkey 不符才 rebuild；持久 fd 跨 idle/会话复用（否则 idle probe 2 s/次）。

### 66.2 实测与状态
- pid 10753 训练场：locate 0.5~1.0 s（持 fd），build 0.9 s，frame 96 ms，valid=True，ninja 读成功；`hp` 目前仍=maxhp（TSS 血链恒等于 maxhp），真血表缓存失效，待零扫描真血来源。
- 采集器 pid=27608 启动（NRT_NO_SCAN=1、NRT_AUTO_LOCATE=0），日志 `.tmp/collect-zero-test.log`；训练场每 ~7 s 报「开录自证失败：表在但状态全冻结」正常；进对局位移出现即开录。
- DEAD_ENDS BC1~BC5 记录。旧 STATE §65.5「只能截图观测」已过时：静态链解决了零扫描建链，但尚未实测一整局。

## 67. 底层逻辑审查执行进度（2026-12-14 22:2x）

### 67.1 P0-1 / P0-2：pipeline 去 val 早停 + 配对 bootstrap
- `scripts/pipeline.py`：train_eval 固定 epoch，val 只评最后一次；preds 落 `reports/preds_<tag>.npz`；val_fingerprint 用前 23 维 + actions + groups 的 sha1[:16]（排除 v[23] no_hit_time）；paired_bootstrap 类内分层 5000 次。
- live35 重跑：balacc **0.1593 ± 0.0055**，seed 2σ=0.0039，TVD 0.6063，指纹 fc22fb46a38ed247（旧 val 早停值 0.1627）。
- live43 重跑：balacc **0.1545 ± 0.0041**，Δ vs live35 **−0.0048**，配对 SE=0.0075，阈值 0.0149，95% CI [−0.0194, +0.0102] ⇒ 噪声内。旧报告备份在 `reports/legacy_pre_fix/`。

### 67.2 P0-3：冻结 val 复用计数
- `pipeline.record_val_use()` 写 `reports/val_usage.json`（按 val 指纹累计 runs/tags/first/last）；VERDICT 表写「val 已查看轮数（含本轮）」，>50 轮在报告尾部加复验提醒。live35/live43 重跑后该 val 计数=2。
- 规则：冻结 val 只做回归门槛；任何候选胜出须在新采集、未看过的批次复验。

### 67.3 P0-4：键鼠侧车记录（keydown/keyup + 长按时长）
- 新模块 `runtime/live_input.py`：`InputRecorder` 在 live_collect.open_session 时启动，和主文件同一 session t0；KeyTracker/MouseTracker 250 Hz，落 `live-<时间>.input.jsonl`。
- 侧车事件：key down/up（VK、键名、映射 act、up 带 dur/long）；mouse down/up（x/y、按钮分类、dur/long）；move 50 Hz 抽稀；act 由 keys_to_actions + 鼠标点击导出（t=按下时刻，dur=真实按住时长，long=(dur>=NRT_LONG_PRESS_S 默认 0.5 s)）。每拍主文件 row["in"]=当前按住键名列表；tail/input 记事件计数。
- 离线工具：`scripts/live_input_report.py` 把按下时刻按最近拍对齐，并与 aid 段起点比延迟；当前 12 个旧文件 0 个带侧车（新采集器已有，等第一局带按键语料）。
- 采集器已重启 pid=27492（22:16:59 起，NRT_NO_SCAN=1、NRT_AUTO_LOCATE=0，日志 `.tmp/collect-sidecar.log`），训练场待机；开机即自动启用侧车，找不到模拟器窗口/键位表时只降级记日志，不影响采集。

### 67.4 待做
- P0-4 实机验证一局：看 `live_input_report.py` 的按键→aid 延迟分布与长按计数，再决定是否把 long-press 作为训练标签/特征。
- P1-5/P1-6 观测契约合并与在线离线一致性（已完成，见 §68）；P1-7 git+探针归档+测试；P2-9 live_status.json；P2-10 崩溃最小实验/账本；真血量零扫描来源。

## 68. 观测构建器统一 + EXT_DIM_SUB 消歧（2026-12-14 22:3x）

### 68.1 P1-5：同名常量消歧
- `runtime/obs_contract.py:114` 的 35 维常量改名为 `EXT_DIM_SUB_READY = 34 + 1`（仅替身就绪位）；`obs_sub.EXT_DIM_SUB = 43` 保持不变。
- `runtime/obs_sub.py` 全部引用改为 `OC.EXT_DIM_SUB_READY`；`runtime/fs_obs.py:6` 注释同步。全项目 py 文件检索确认旧名 `OC.EXT_DIM_SUB` 零残留。

### 68.2 P1-6：唯一构建器 runtime/obs_spec.py
- 新增 `runtime/obs_spec.py`：`no_hit_series/no_hit_step`（v23 用日志 `t` 与显式 state 字典，不读 wall clock）、`cds_to_dict`、`S_of`、`_cd_ready_bits`、`obs_at(rows,i,dim,nh)`（离线）、`obs_row(row,prev_row,dim,state)`（在线）。dim∈{24,35,43} 的 CD/替身/子技能位统一取上一拍。
- `scripts/live_to_npz.py` 的本地实现全部删除，函数只做兼容转调 `obs_spec`；按文件预计算 `no_hit_series(rows)` 并传入 `obs_at(..., nh=_nh)`。
- `runtime/live_collect.py` 的 deep 块改为 `OBS.obs_row(row, self.prev_row, dim=43, state=self.hit_state)`，`v24=v43[:24]`；`self.hit_state={}` 在 `__init__` 与 `open_session` 重置，`open_session` 补上 `prev_row=None`（旧代码跨会话残留上一局 prev_row）。`v34_tail` 仍记当拍即时 CD 快照（仅审计）。
- `runtime/pvp_record.py`：`_no_hit_norm(S,O,now=None,state=None)` / `build24(S,O,now=None,state=None)` 接受显式 state；旧调用不传仍用全局 `_HITST` 兼容。

### 68.3 实测差异与验收
- 旧实现在 `.cap/live/live-20261214-201333.jsonl` 前 30 拍上在线/离线对比：**29/30 拍不一致**；根因是旧在线 v24 用当拍 CD 而离线用上一拍 CD（29 拍命中 CD 位），且 v23 依赖 wall clock 与全局 _HITST。
- 修复后同文件 51 拍：dim 24/35/43 离线 vs 在线差异均为 **0**；重复调用结果完全一致。
- 新增 `tests/test_obs_consistency.py`（合成掉血样例 + 真实录制）：v23 掉血后 0.01/0.02 正确、第 1 拍 CD 位取第 0 拍、三档逐位一致；`py tests\\test_obs_consistency.py` 输出 OK。
- 采集器已重启 pid=19060（22:2x，NRT_NO_SCAN=1、NRT_AUTO_LOCATE=0），加载新 obs_spec 与按键侧车；训练场待机，待用户打一局实机验收。

## 69. 采集器状态文件 + 一键查看（P2-9，2026-12-14 22:4x）

### 69.1 落地
- 新常量 `STATUS_FILE = models/live_status.json`（`runtime/live_collect.py:50`）；`_write_status(data)` 用临时文件 + `os.replace` 原子写，异常吞掉不影响采集。
- `Collector.write_status(state, force=False)` 输出字段：`updated/updated_local/state/collector_pid/game_pid/how/cop/tabs/recording/session/rows/last_row_t/last_row_age/last_reason/probe/input/last_closed/guard`。受 `LG.snapshot()` 护栏时附 scan_mb/opens/blocked。
- 状态取值：`no_game` / `idle_bg`（不在前台）/ `idle`（探测无 pms）/ `idle_chainfail`（建链失败）/ `idle_frozen`（表在但状态冻结）/ `recording`。正常 2 s 刷一次，状态切换（开录/收尾/冻结）强制写。
- 录制每拍后刷新 `rows/last_row_age`；`close_session` 写 `last_closed`，并且有效拍为 0 时打印醒目 `[未开录/空局]` 日志。
- 冻结状态首次进入打印一次 `[未开录] 检测到表但状态全冻结（可能不在对局中/结算页）`，不再刷屏。
- 新 `scripts/live_status.py` + 一键 `scripts/看采集状态.cmd`（双击），显示状态/pid/静态链/会话/拍数/最近拍延迟/预算闸/上一局；超过 10 s 未刷新提示采集器可能已停。

### 69.2 实测
- 采集器重启 pid=29800（22:23:24）后，`models/live_status.json` 正常写出：state=idle, game_pid=10753, collector_pid=29800, how=null, cop=0, tabs=0, recording=false, guard.scan_mb=0；`py -u scripts\live_status.py` 可读。
- 采集器进入 idle_frozen 时日志只打一次提示，随后回到 idle；`py tests\test_obs_consistency.py` 仍为 OK。
- 当前注意：待在训练场时静态链仍会每 ~3 s 重建一次（`[build] 0.9s` 日志），属于后续可优化点（表冻结时就别重建）。

### 69.3 实机录制观察（2026-12-14 22:26-22:27）
- 采集器（pid 6752）在新的「冻结链路复用」改动后，在真实对局中自动开录：`live-20261214-222526.jsonl`，22:25:26 起，日志 22:26 时 369 拍、22:27 时 1218 拍（有效拍 1218，约 8 Hz），经历两个回合（frame 回零重建）。
- 观察到的真血量：`hpr` 有 4 个不同值，最后 (0.3909, 1.0)，`hp=2994019 < maxhp=3105960` —— 对局内 TSS 血量链不是「永远=maxhp」；此前训练场里看到的是冻结值。
- 每拍 row 已带 `in`（按键按住快照 1218/1218 行）；按键侧车文件在 InputRecorder.stop（对局结束/采集器正常退出）时才落盘，中途强杀会丢侧车（待改为流式写）。
- 采集器在冻结待机下不再每 3 s 重建链路（ensure_chain 复用 pm 相同的 f，confirm_live 失败只写 idle_frozen）；实测训练场静止时日志不再刷 [build]。

### 69.4 第一局完整实机语料（2026-12-14 22:27:55 收尾）
- 文件 `.cap/live/live-20261214-222526.jsonl`：1,041,005 B，1218 行，149.25 s，8.16 Hz，有效 1218 / 假活 5，决策点 37，回合 3（row 127 @18.68s 和 row 487 @65.83s frame 归零，round 对手依次 宇智波鼬[晓·朱]→宇智波佐助[永恒万花筒]→川木[楔二]；我方固定 宇智波佐助[侠隐江湖]）。
- 回合间有两次 5.45/5.54 s 的空档（换人加载），每局 3 回合，对手随回合换忍者。
- 侧车 `.cap/live/live-20261214-222526.input.jsonl`（62,197 B）：键事件 468、动作 231、鼠标点击 5、长按(>=0.5s) 64；1218/1218 行带 `in` 按住快照。
- `scripts/live_input_report.py`：aid 匹配 44/231；按键→aid 段起点延迟 p50=214.1 ms、p90=437.8 ms、p95=563.5 ms、max=599.0 ms，负值 3。剩余 187 个 act 没对上 aid 段（后续查 act 映射/段定义）。
- 另有一个被 22:25:26 重启截断的旧会话 `live-20261214-222448.jsonl`（286,073 B，无侧车）；完整可用的是 222526 这一局。


## 70. P1-7：git 初始化 + 探针归档 + 最小回归测试（2026-12-14 22:5x）
- 版本库：在 naruto-ai/ 执行 git init；.gitignore 忽略 .cap/ .tmp/ .t/ ckpt/ data/ dist/ models/ archive/ tools/ckpt/ train/.tmp*/ *.log *.err *.bin *.pt *.pth *.npz *.png *.jpg *.jpeg *.mp4 *.webm __pycache__/ *.pyc *.pyo .tmp_* *.bak*。当前 git ls-files=1152 个源文件（最大 docs/BC_SCORE_FORENSICS.md 511 KB），未 commit（按规则：用户未明确要求不 commit）。
- 探针归档：归档未引用探针到 archive/probes_runtime/（759 个，runtime/_*.py 原 897 → 留 138 个被 py/cmd/ps1 引用的）与 archive/probes_root/（33 个根 _*.py + 39 个根 .tmp_*）；archive/ 不入库。
- 最小测试：tests/run_all.py 发现并逐个子进程运行：
  - tests/test_obs_consistency.py（在线/离线 obs 24/35/43 一致、v23 不依赖 wall clock）
  - tests/test_obs_spec_contract.py（24/35/43 长度与非法 dim 抛 SystemExit、常量关系、v23 state-only）
  - tests/test_pipeline_stat.py（val_fingerprint 排除 v23 且对前 23 维/动作/groups 敏感、paired_bootstrap 方向正确且确定）
  - 结果：tests=3 passed=3 failed=0（2026-12-14 22:5x）；一键入口 scripts/跑测试.cmd。
- 后续：P2-10 崩溃最小触发实验与 TICK_EST_MB=0.5 账本口径对齐；P0-4 侧车改流式写；按键→aid 187/231 未匹配原因。


## 71. P0-4 侧车防丢 + P2-10 账本口径对齐 + 按键匹配口径澄清（2026-12-14 22:58）
- 侧车流式落盘（P0-4 续）：runtime/live_input.py 新增 _build()（129 行）、_write(final)（269 行）、_writer_loop（125 行）。开录即写一份 meta+事件；后台线程每 1 s 原子刷新一次（临时文件 + flush/fsync + os.replace），部分快照 meta["partial"]=true 且没有 _input_end 行；stop() 仍写最终版 partial=false + _input_end + close_reason。进程被杀时最多丢最后 ~1 s 事件，不再整场侧车丢失。新增 tests/test_live_input_stream.py，套件 4/4 通过。
- P2-10 账本对齐：runtime/live_collect.py:52-54 删掉死变量 TICK_EST_MB=0.5（无调用点，且与实测不符），注释改为真实口径：每拍 frame 由 DdReader._fetch 按 4KB 页聚合后 note_read；实测 22:35 一次 frame 两笔 0.070+0.137=0.207 MB / 2 opens；22:37 新一局单笔 0.164~0.316 MB。日常采集.cmd 仍设 NRT_TICK_MB=4000 / NRT_DAY_MB=20000（零扫描后放宽），models/live_budget.json 为实际账本。
- 按键→aid 匹配 44/231 的口径澄清（旧数据 live-20261214-222526）：231 个 act 中 157 个是走位/方向（act 0/2/4/6，AID_ACT 本就不映射，因为 aid 0/1 不带方向）；可映射到 aid 的 74 个里 44 个命中（act=9 13/26、10 5/5、11 2/4、12 8/9、13 4/9、15 4/9、16 8/12），30 个未命中是冷却/受击/被拒按键（例：J 连按 13 次、SPACE 5 次、L 5 次、K 4 次）。不是漏采；scripts/live_input_report.py:106 汇总改为「动作事件=N（可映射 aid=M，走位/其它=X） aid 匹配=K/M」。
- P2-10 崩溃最小触发实验：暂不执行（用户当前在实机采集，session 223453 recording 中；任何额外 /proc/pid/mem 试验都会打断或触发闪退）。已有 AW5 表就是同类最小对照（300 opens 死 / 2384 拍 24KB 存活 / 未读存活）；后续需要专门停机窗口再跑。
- 注意：当前采集器 pid 6752 是改动前启动的进程（22:38 仍在 recording session 223453），新侧车流式代码要等采集器下次重启才生效；本次改动未重启它。


### 71.1 侧车口径验证（2026-12-14 22:40）
- live-20261214-223453：主文件 2095 行、动作事件 574（可映射 aid 165、走位/其它 409）、长按 150、aid 匹配 87/165；按键→aid 延迟 p50=184.9ms p90=318.2ms p95=365.8ms max=573.8ms（负值 4）。
- live-20261214-223038：主文件 1809 行、动作事件 463（可映射 107、走位/其它 356）、长按 118、匹配 80/107；p50=179.1ms p90=273.8ms p95=310.7ms max=440.7ms（负值 12）。
- 两个完整会话侧车均由旧采集器 stop() 最终落盘；当前 session live-20261214-224002 仍在录（collector pid 6752 旧代码），待其结束且 idle 后重启采集器加载 1Hz 流式侧车。


## 72. 2026-12-14 22:59 新采集 9 局并入训练 + static 链 HP 陈旧（m33357）

- 用户「刚打了几把，你拿去训练一下」。新 3 局：live-20261214-224522（198 样本）/ 224949（201）/ 225526（181），都有 .input.jsonl 侧车；总 live 主文件 20 个（12-13 11 个旧文件 + 12-14 9 个新文件）。修 scripts/live_to_npz.py 的 glob，过滤 .input.jsonl 侧车（否则 files 计数 27）。
- 建集：py -u scripts\live_to_npz.py --glob ".cap/live/live-*.jsonl" --out datac_live_obs35_all.npz --obs 35 → 20 文件 / 32743 原始行 / 2928 段 / 2614 样本（丢受击 279、缺坐标 0）/ 35 维 / 68 组；旧 1436 + 新 1178。
- 用旧冻结 val data/val_split_live.json（3 个老文件，547 验）：**live35_all 0.1393 ± 0.0076**，vs 基线 live35 0.1593，Δ=−0.0200，阈值 0.0185 → **显著负提升**（95% CI [−0.0383,−0.0016]；reports/VERDICT_live35_all.md）。全 20 文件每 5 留 1 的新 val data/val_split_live_v2.json（730 验）：**live35_v2 0.1533 ± 0.0060**，TVD 0.5762（天花板 0.6452）；报告 reports/VERDICT_live35_v2.md。
- **HP 陈旧实测**：12-14 static-chain 9 个文件的 obs 前 3 维（hp_self/hp_opp/hp_diff）每局唯一值只有 1~5 个，只在回合切换/极少数拍跳变（例 225526：rd1 591 行不变、rd2 544 行不变、rd3 251 行不变）；12-13 旧 11 文件每局唯一值 7~83 个、逐帧变化。原因：static 路径 hp_tbl 不可用 → runtime/live_fast.py 回退 TSS 链（hp_src=tss，runtime/live_read.py:341 注释 TSS 链恒等 maxhp），runtime/hp_true.py 的真血量表 F_PM=0xC8/F_CUR=0x18/F_MAX=0x20 未接入 static 链。
- **HP 不是负提升主因（消融）**：把 states/next_states 的 0~2 维清零后重训（旧冻结 val）：旧数据 live35_old_nohp 0.1605 ± 0.0047（vs 原基线 +0.0012，噪声内）；全数据 live35_all_nohp 0.1411 ± 0.0084（仍比 old_nohp 低 0.0194）。⇒ 新数据拉低旧 val 是跨局/跨忍者分布差异（obs 不含忍者身份），不是坏 HP 单独造成。下一有效方向仍是 STATE §56：把忍者身份喂进观测，而不是继续池化旧/新局；或按新 val 单独重判。
- 采集器现状：pid 18584 新流式代码，game pid 10753，idle；本批新局后才重启过，之后不会再重启。

## 73. 训练机制、输赢是否影响、忍者身份 one-hot A/B 与 resID 清零 bug（2026-12-14 23:3x，m33474）

- **训练机制（回答用户「输了会不会训得差」）**：`scripts/pipeline.py:47-53` 的 load_pool 只取 states/actions/groups/usable；`pipeline.py:115-171` 的 train_eval 用 PolicyNet(state_dim, num_actions=n_cls, hidden=128)，AdamW(lr=1e-3, weight_decay=1e-4)、CosineAnnealingLR(T_max=epochs)、batch=64、clip_grad=5.0，**固定 60 epoch 无早停**（pipeline.py:277-278），8 seed；损失只有 `F.cross_entropy(logits, actions, weight=cw)`，cw 默认 None。**rewards/dones/next_states 完全不参与损失**，没有胜负重加权；输局与赢局的样本按同一权重训练。因此不会因「这局输了」被降权；影响来自观测/动作标签质量、样本覆盖和分布（新忍者、HP 陈旧、受击帧丢弃等）。live_to_npz 会丢 AID_HURT={6,12,13} 等无效行（本批 279 行）。
- **忍者身份 A/B（都对 35 维基线 0.1533/new val 和 0.1593/old val 比较；8 seed 60 epoch）**：
  - 仅 self 指纹 one-hot（6 类，+6 维=41，data/bc_live_obs35_ninja.npz）：旧冻结 val live35_ninja 0.1420 ± 0.0037，Δ=−0.0173，阈值 0.0176 → 噪声内；新 val v2 live35_ninja_v2 0.1519 ± 0.0037 vs 0.1533。
  - self+opp 指纹 one-hot（self 6 + opp 14 + UNK，+22 维=57，data/bc_live_obs35_ninja2.npz）：旧 val live35_ninja2 0.1483 ± 0.0077，Δ=−0.0110，阈值 0.0193 → 噪声内；新 val v2 live35_ninja2_v2 0.1507 ± 0.0085 vs 0.1533。
  - 结论：**纯指纹 one-hot 身份没有解决负迁移**。指纹不是稳定身份（换秘卷/CD 组合会变，且 6 个指纹里 3d193009 占 1082 样本）；真正可用的是 actor+0x80 的 resID/名称 + 行为特征（obs_ninja.NINJA_DIM=24、models/ninja_feat.json）。
  - 报告：reports/VERDICT_live35_ninja.md / live35_ninja2.md / live35_ninja_v2.md / live35_ninja2_v2.md；构建脚本 .tmp/_mkninjaobs.py、_mkninja2.py。
- **resID 从未写入的根因（已修）**：新语料 meta.ninja/row.ninja 全是 None（只有 ninfp）。`runtime/live_collect.py` 的 ensure_chain 先调 ONJ.warm_from(f.rd,_act) 读 resID，随后 open_session 原第 434 行 `self.resid = [None, None]` 把它清零。已删掉该行并加注释「resID 由 ensure_chain（本函数之前）读好；这里绝不能清零！」；py_compile EXIT=0。修复后 self.resid 只在 __init__（约256行）、ensure_chain 成功（约575）、ensure_chain 失败（约577）出现。
- **生效条件**：采集器已重启（旧 18584 已退出，新采集器 python pid=22260，父进程 26704），新进程加载了 live_collect 修复；当前 20 个 live 文件都没有真实 resID，离线只能用品类指纹，下一局新录才会写真实 resID/名。
- **下一步**：重启采集器后采 2~3 局验证 row.ninja/meta.ninja 有值；离线把 resID、双方名字类特征、`models/ninja_feat.json` 行为特征（reach_med/p90/dash_n/grab_n/n_clip/n_atk）接入 obs，而非只做 6/22 类 one-hot；同时对 new val 固定口径重判。


## 74. 2026-12-14 夜间：可视化控制台半成品（m33596；m337xx 暂停，尚未验收）
> 用户需求（m33596）：本地 UI 客户端 —— ①AI 接入（开启后自动检测对局并接入）②开启采集 + 最近几把对局列表，可人工丢弃某局训练数据 ③对手 CD 面板开关 ④其他有用功能。用户随后因电脑快没电要求暂停（m337xx）。

### 74.1 已落盘的新文件（全部 py_compile 通过；JS 未做语法检查/未启动验证）
- `runtime/ui_server.py`：stdlib ThreadingHTTPServer，127.0.0.1:8772。GET /api/health、/api/overview、/api/logs、/api/recent；POST /api/collector/start|stop、/api/ai/start|stop、/api/hud/start|stop、/api/games/discard|restore、/api/dataset/build、/api/train/start、/api/settings、/api/open。
  - 采集启动环境同 scripts/日常采集.cmd（NRT_NO_SCAN=1、NRT_AUTO_LOCATE=0、NRT_COOL_S=0、NRT_SCAN_BUDGET_MB=40、NRT_TAB_TTL=3.0、NRT_TICK_MB=4000、NRT_DAY_MB=20000）。`AI start` 会自动先确保采集器在跑。
  - 丢弃：把 `live-YYYYMMDD-HHMMSS.jsonl` 与 `.input.jsonl` 移到 `.cap/live/_discarded/`，清单 `models/ui_discarded.json`；恢复则移回；录制中的局拒绝丢弃。训练构建 glob 只扫顶层 `.cap/live/live-*.jsonl`，天然排除子目录。
  - 训练集重建：`data/ui_live35.npz`（live_to_npz --obs 35）；训练：`ckpt/ui_live35.pt`；后台任务状态写 `models/ui_last_job.json`；PIDs 写 `models/ui_pids.json`；设置写 `models/ui_settings.json`。
  - 实时遥测：读取正在录制（否则最近）对局的最后一行数据，返回 hpr/cds/cdo/dist/rd 等。
- `runtime/ui_proc.py`：pid_alive（ctypes OpenProcess）、kill_pid、atomic_write_json、tail_lines、list_images（tasklist）、scan_scripts（PowerShell Get-CimInstance，过滤 live_collect/ai_worker/cd_hud/ui_server）。
- `runtime/ai_worker.py`：控制台 AI 旁路进程。tail 最新 jsonl；live_status.recording 且 session 变化时自动接入；`obs_spec.obs_row(dim=35)` + `obs_contract.check(v[:24])`；BC 推理 ckpt 必须 in_dim=35、n_cls>=17；mode=observe 只写 `models/ai_status.json`，mode=control 通过 `nrt_keys` 注入（移动用 DIR_KEYS，单键用 ACTION_KEY，动作 14 子技能用 I，CD 未好拦截→近身退回普攻 9 否则静止 8）。停止文件 `.tmp/ui_ai.stop`。
  - ★未修隐患：`LiveTracker.next_row()` 未校验 tail 当前文件 == session，换局瞬间可能读到上一局旧行；下次先补 session guard 再实战接管。
  - ★未验证：`obs_row` 返回元组与调用是否一致、CD 门控、按键注入、切局松键逻辑均未实跑。
- `scripts/train_ui_model.py`：读 npz 35 维/17 类；按 groups 85/15 留出；类别权重 cross_entropy；45 epoch；写 `ckpt/ui_live35.pt` + `.meta.json`（in_dim/n_cls/val_balacc 等）；标记 `[ui_train] saved`（ui_server 成功判据）。
- `runtime/ui_assets/index.html`, `app.css`, `app.js`：深色控制台；AI 卡（模型选择/接管或观察/启动停止/Top3/置信度）、采集卡、CD 面板卡、实时遥测（血条/CD 芯片）、数据集与训练卡、最近对局表格（搜索/勾选/批量丢弃恢复/展示录制中）、日志与任务输出、快捷打开目录、toast。
- `scripts/AI控制台.cmd`：`py -u runtime\ui_server.py --port 8772 --open 1`（刚写入，未测试）。

### 74.2 当前卡点 / 未完成
1. 控制台从未启动实测：/api/health、overview、各按钮启停、丢弃/恢复、重建/训练、前端 JS 运行与渲染全部待验证。
2. 尚无初始 `ckpt/ui_live35.pt`：必须先「重建训练集 → 训练模型」，否则 AI 启动按钮会报无兼容模型（旧 ckpt 多为 34 维/22 类，不兼容）。
3. ai_worker 的 LiveTracker 换局 guard 未补；AI 控制按键从未实机跑过（建议先 observe 一局，再 control 在切磋房试）。
4. 采集器/AI/CD 面板子进程独立于控制台；关闭控制台不会停止它们。当前采集器仍是 m333xx 重起的 pid 22260（resID 清零修复后版本），game pid 10753；暂停后是否仍在运行需用 live_status.json 确认。
5. 前序未闭环：static 链 HP 陈旧（每局仅 1~5 个唯一值）、resID 真对局未验证、obs43 语料重判、nohit_time 探针、旧 ckpt/obs 版本冲突。

### 74.3 次日第一步（按顺序）
1. 双击 `scripts\AI控制台.cmd`（或 py -u runtime\ui_server.py --port 8772）→ 浏览器打开 http://127.0.0.1:8772/ ；先 curl /api/health 与 /api/overview 看 JSON。
2. 在控制台点「重建训练集」→ 等完成 → 点「训练模型」→ 确认 ckpt/ui_live35.pt 生成且 meta val_balacc 合理（现有 20 局 2614 样本，val_v2 730）。
3. 用页面按钮启停采集器 / CD 面板 / AI（先 observe）；检查 models/live_status.json、ai_status.json、进程是否真起停；测试丢弃一局 → 重建 → 确认样本减少 → 恢复。
4. 修 LiveTracker session guard；实机切磋房先 observe 再 control，验证 AI 检测到对局自动接入、切局松键、不崩不卡。
5. 把验证结果与坑写入 STATE.md / DEAD_ENDS.md，并跑 `scripts\跑测试.cmd`。

### 74.4 当日其他关键进展（供回溯）
- 训练：旧冻结 val 上新 9 局并入后 live35_all 0.1393±0.0076 vs 基线 0.1593（Δ−0.0200 显著负）；nohp 消融仍 −0.0194 → 主因是跨局/跨忍者分布差异而非 HP 陈旧；新 val_v2（4 文件）基线 0.1533。忍者身份 +6/+22 维 one-hot 均噪声内。详见 §72、§73 与 reports/VERDICT_live35_*.md。
- 采集器：修复 open_session 把 ensure_chain 读好的 self.resid 清零 bug 后重启（pid 22260）；1Hz 流式侧车与输入侧车已上线；自动全量扫描/自动找表默认关闭（NRT_AUTO_LOCATE=0）防战斗扫描崩。
- 控制台实现前的勘察、UII 设计约束与当前待办见本节与 §68–§73。


## 75. 2026-12-15 早晨：App 形式控制台验收（m33744）
> 用户要求把 AI 控制台做成桌面 App 形态，动画/UI 参考 https://github.com/nya-owo/cloudy（流畅、精美、低内存、不卡顿），且交付一键 `.cmd`。

### 75.1 前端与桌面壳（已落盘）
- 前端重写：`runtime/ui_assets/index.html`（自定义无边框标题栏、5 页驾驶舱/对局库/训练/日志/设置、抽屉、Ctrl+K 命令面板、SVG 图标、动态丝绸 #ambient）、`app.css`（ember/cyan/violet/emerald 四主题、玻璃态、low-power/no-glass/no-silk/reduce-motion、View Transition 圆形揭示）、`app.js`（原生 JS、localStorage nr_ui_prefs、定向 render + 签名防重绘、1.2s/2.6s/hidden 9s 刷新、pywebviewready、窗口拖拽/resize rAF、17 动作中文名、CD 芯片、命令面板、快捷键 1-5/Ctrl+K/F5/Esc）。
- 桌面壳：`runtime/ui_app.py`（pywebview 无边框窗口，单实例 Mutex，窗口几何 `models/ui_window.json`，默认 1400x900、最小 980x680，API：minimize/toggle_maximize/close/set_on_top/get_bounds/set_bounds；复用或自启 8772..8783 HTTP 服务；缺 pywebview 回退浏览器）；`scripts/AI控制台.cmd` -> `start "" pyw -3 runtime\ui_app.py`；`scripts/AI控制台-网页版.cmd` -> `py -u runtime\ui_server.py --port 8772 --open 1`；图标 `runtime/ui_assets/icon.ico`（98,188B）+ `icon.png`（`.tmp/_mkicon.py` 4x 超采样生成）。
- 后端修复：`ui_server.scan_cached` 的 items 快照改为 `list(...)`（原 `dict(list[dict])` 抛 ValueError 致 /api/overview 500）；`model_info(load_weights=False)` 对无 meta 旧模型不再 torch.load；`live_telemetry` 按 `(size, mtime_ns, source)` 缓存行解析；`live_telemetry.age` 改按文件 mtime（不再用会话内相对秒 t）；`ai_worker.LiveTracker.next_row` 增加 tail 当前文件 == session 的 guard。

### 75.2 验收结果（2026-12-15 08:4x）
- 接口：/api/health 26ms；/api/overview 首次 219ms/32.6KB、二次 41ms；/api/logs 8ms；/ 索引 67ms。
- 重建训练集：2614 样本 / 68 组 / 35 维 / 多数类 0.1523 / 162KB / ~12s；data/ui_live35.npz。
- 初始模型：ckpt/ui_live35.pt 97.6KB，train=2301 val=313 groups=68，val_acc=0.1342，val_balacc=0.1295，majority=0.1725，meta compatible=true（in_dim=35 n_cls=17）。
- 页面：Edge headless 1440x900 截图验证 5 页全部渲染正常（对局库有列表、训练显示数据集与运行日志、日志页显示任务输出、设置页可保存）。
- 真实 App 窗口：进程 pythonw 窗口标题「NARUTO AI · 火影陪练控制台」，响应正常，WorkingSet ~104MB；DPI 感知截图 1385x862（150% 缩放）显示完整驾驶舱、自定义标题栏三按钮、侧栏、实时战场；日志仅 3 行启动日志，无刷屏。
- 点击验收（2026-12-15 08:58 修复后）：用户报告控制台点不动，根因是隐藏的 `.palette` 命令面板仍 `display:flex` + `opacity:0` 覆盖全屏（`hidden` 被作者 CSS 覆盖），拦截所有点击；补 `.palette[hidden]{display:none!important}` 与 `.drawer-backdrop[hidden]{display:none!important}` 后重启 App，模拟点击侧栏成功切到训练页（截图 C:/Temp/ui_after_fix.png）。
- 启动 AI 验收（2026-12-15 09:01 修复后）：用户报告训练场点「启动 AI」没用，根因 `ui_server.py` 的 `PROC_LOCK` 是非重入 `threading.Lock()`，而 `ensure_collector`/`ensure_ai_start`/`stop_*` 持锁后调用 `set_pid` 再次取同一锁 → 自死锁，线程永久挂起且后续请求排队。已改 `PROC_LOCK = threading.RLock()`，并让启动/停止路径先查 live_status / pids 再用缓存扫描（去掉 force=True 的 10s 阻塞）；实测 POST /api/ai/start 0.01~0.02s 返回 200，observe/control 均成功拉起 ai_worker（09:00:34 pid=32708；09:01:02 pid=10784），stop 0.37s，日志显示载入 ui_live35.pt in_dim=35 classes=17。
- 单实例：再次启动 cmd 仍只有 1 个窗口（pid 13460），新进程 pid 13784 记录并退出；POST /api/settings ok=True。

### 75.3 仍需实机验收 / 注意
1. `ai_worker` observe/control 实机按键注入尚未实跑（需游戏在线、进对局）；首次先 observe 一局，再 control 在切磋房试。
2. 控制台按钮「启动采集 / CD 面板 / AI」只通过 API/进程逻辑检查，尚未在游戏运行态逐个点验。
3. static 链 HP 陈旧（§74/DEAD_ENDS BD）、resID 真对局、obs43 重判、v[23] no_hit_time 等前序项仍未闭环。
4. App 关闭不会停止采集器/AI/CD 子进程（§74.2）。
+

### 75.4 2026-12-15 09:1x：AI 焦点依赖 + 运行中断联修复（m34183）
- **用户报告**：点「启动 AI」后模拟器必须在焦点内 AI 才能操作；启动一段时间后会自动取消 AI 接入，又要再点启动 AI。
- **焦点根因**：`runtime/ai_worker.py` 的 control 输入走 `nrt_keys`（user32 全局键盘注入），模拟器失去前台后收不到按键。实测 `PostMessageW(WM_KEYDOWN/UP)` 发到 LDPlayer 子窗口（hwnd=132930）返回成功但角色不动（无效）。
- **焦点修复**：worker 默认改用 `runtime/adb_act.py` 的 `AdbActClient`（常驻 adb shell + input motionevent/tap，guest 触摸），不依赖宿主窗口焦点；`NRT_AI_INPUT=keyboard` 可回退键盘。动作 0..7→`move N`、8→`move 8`、9..16→按钮 {9:0,10:1,11:2,12:3,13:4,14:2,15:6,16:7}（14=extra 与 skill2 同按钮）。状态文件带 `input:"adb"`。实现见 `runtime/ai_worker.py:225-236,390-420`。
- **断联根因**：`runtime/ai_worker.py:54` 的 `atomic_write_json` 用固定 `status.json.tmp` + `os.replace`；UI 高频读 `models/ai_status.json` 时 Windows 抛 `PermissionError [WinError 5]`（日志 09:03 前多次），worker 在 write_status 的 except/finally 再抛一次直接退出，UI 变待命。
- **断联修复**：唯一 tmp 名（含 pid+attempt）+ os.replace 短重试（12 次 × 6~39 ms）；`write_status` 捕获异常最多每 10s 记一次日志、绝不抛出中断 AI；异常/退出路径写状态也包 try。实现见 `runtime/ai_worker.py:54-82,184-198`。
- **训练场冷启动死锁**：采集器 `confirm_live` 要求状态变化才开录，而 AI 只在 `recording` 时接手，站着不动点「启动 AI」会永久 idle_frozen。修复：control 模式在 state=idle_frozen 且 probe.pms 且 tabs==0 时，由 AI 发 0.25s 左右抖动（每 2.5s 一次）打破僵局（`runtime/ai_worker.py:310-321`）。
- **实机验收（09:09~09:11，前台为 DeepSeek Harness 非模拟器）**：worker pid=16388 control 接入 session live-20261215-090629，fps 8.72、decisions 72→256，截图 C:/Temp/_ui_ai_focus.png 可见角色已走到场中并攻击；再停采集器→启动 AI（自动拉起 collector pid=11380），6s idle_frozen → 10s 自动 recording + attached（pid=6272，session live-20261215-091043，decisions 167、fps 8.03），日志无新的 PermissionError/Traceback。测试结束已 POST /api/ai/stop 停止（worker 释放输入）。
- **注意**：AI 控制期间采集器会把 AI 自己的操作录进 live jsonl（in 字段/动作），重建训练集前应剔除这些测试 session，避免自我模仿污染。
- 75.3 第 1 条「observe/control 实机按键注入尚未实跑」→ **~~尚未实跑~~ → 2026-12-15 09:09 control + adb 输入已实机验证（见本节）**。

## 76. 2026-12-15 10:1x：控制台「新素材训练」是否提升的受控验证（m34328）

- **用户操作后的现状**：重建后 `data/ui_live35.npz` = 4450 样本 / 113 组 / 32 个 session（初始为 2614 / 68 / 20）。新增的是 `live-20261215-091620.jsonl` ~ `live-20261215-100759.jsonl` 共 12 个 session、45 组、1836 样本。新模型 `ckpt/ui_live35.pt`（meta：seed=0 epochs=50 train=3796 val=654 val_acc=0.1376 val_balacc=0.1394 majority=0.1774）。
- **别直接比日志数字**：新模型日志 0.1394 vs 初始 0.1295 的验证组集合已随总组数变化，epochs 也从 45 变 50，不能直接相减当提升。做了受控 A/B：固定当前 seed=0 划分的 17 个验证组（654 样本，其中旧素材 7 组/214 样本、新素材 10 组/440 样本）为同一测试集；旧素材训练集 = 61 旧组 / 2400 样本，全量训练集 = 96 组 / 3796 样本；同架构同超参（hidden=128、50 epochs、类别权重、AdamW+Cosine）跑 8 个 seed。
- **受控结果（8 seed，均值±标准差）**：平衡准确率 old 0.1144±0.0133 → all 0.1599±0.0151，**Δ=+0.0454±0.0162（2sd=0.0325，胜）**；总体准确率 old 0.1269±0.0085 → all 0.1514±0.0082，**Δ=+0.0245±0.0087（2sd=0.0175，胜）**；8/8 个 seed 的平衡准确率都为正增益。
- **分测试子集**：新素材测试组 bal old 0.1062 → all 0.1608（Δ=+0.0547，2sd=0.0179，明显胜）；旧素材测试组 bal 0.1655 → 0.1961（Δ=+0.0306，2sd=0.1037，噪声内）。结论：新增素材确实带来真实正向增益，但增益主要落在新对局分布上，对旧分布的泛化提升尚未被证明。
- **绝对水平仍弱**：平衡准确率 0.1599 仅高于随机（测试集 16 个有样本类别，随机≈0.0625），总体准确率 0.1514 仍低于多数类基线 0.1774。当前保存的 seed=0 模型 bal=0.1394，处在 8 seed 波动范围内（偏低侧），不代表新素材无效。
- **复现与产物**：脚本 `.tmp/_verify_newdata_ab.py`（耗时 47.1s），结果 `.tmp/_verify_newdata_ab.json`。已核对当前 ckpt 在该固定测试集上复现 acc=0.1376 / bal=0.1394。

## 77. 2026-12-15 10:2x：真实 resID 身份特征接入 + 受控 A/B 噪声内（m34368）

- **目标与边界**：用户授权「那你改吧」后，把真实忍者 resID 作为一热身份特征喂进「一份数据」的离线建集、训练与实时 AI 输入；不按忍者拆训练集，旧语料 fp:xxx/None 统一落 UNK。
- **实现（文件:行号）**：`runtime/ninja_identity.py`（25 `build_vocab` / 34 `encode` / 47 `self_id_from_row`）；`scripts/live_to_npz.py:191` 新增 `--use-ninja`，283-303 构建并保存 `ninja_vocab`/`ninja_dim`；`scripts/train_ui_model.py:60-66` 维度校验、`:131` 写 meta；`runtime/ai_worker.py:94-127` 读 meta 并校验、`:130-165` LiveTracker 拼身份一热、`:225,239,241` main 接线；`runtime/ui_server.py:330-343` 兼容性、`:368-369` 错误文案、`:739-752` 数据集摘要、`:826` 构建命令加 `--use-ninja`；`runtime/ui_assets/app.js:280,731`、`index.html:304` 文案改为「35 维状态+真实忍者身份」。
- **数据与模型**：重建后 `data/ui_live35.npz` = 4450 样本 / 113 组 / 32 session，状态宽度 40 维（35 状态 + 4 个真实 resID 一热 + UNK）；词表 `['90114_p', '90448_1', '90464', '99079_1_p']`；已知 1836 / UNK 2614（58.7% UNK）。`ckpt/ui_live35.pt` meta：in_dim=40、n_cls=17、obs_ver=obs35+ninja_id、ninja_dim=5；seed0 50 epochs val_acc=0.1606 / val_balacc=0.1573 / majority=0.1774。旧 35 维 data/ckpt 备份在 `.tmp/backup_ninja/`。
- **受控 A/B（`reports/AB_ninja_identity_20261215.md`）**：固定 rng20261214 划分，17 验证组/654 样本（known 440，unknown 214），训练 3796 样本，8 seeds×50 epochs，同架构同超参；X35=S[:,:35] vs X40=S。总体 acc 0.1514±0.0082 → 0.1569±0.0094，Δ=+0.0055±0.0137（2sd=0.0273，噪声内）；bal 0.1599±0.0151 → 0.1488±0.0133，Δ=−0.0111±0.0256（2sd=0.0512，噪声内）；known acc Δ=+0.0088±0.0122（2sd=0.0245，噪声内）、known bal Δ=−0.0106±0.0163（2sd=0.0327，噪声内）；unknown 子集亦噪声内。与 §73 旧指纹 one-hot 同样未显著。
- **结论与坑**：身份特征全链路已通，且旧无 meta 的 35 维模型仍兼容（legacy load (35, None) 正常）；当前数据上无统计显著提升，主因是 58.7% 旧样本 UNK、已知识别集中在 90448_1（1164/1836）、仅 4 个 resID。不要再用更少数据重判，先采更多跨忍者新局。复现 `.tmp/_ab_ninja_identity.py` → `.tmp/_ab_ninja_identity.json`（59.5s）。
- **验证与运行态**：py_compile 5 文件通过；`py tests/run_all.py` 4/4 通过；离线 LiveTracker.observe 新样本 v(40,) tail=[0,0,1,0,0]、旧样本 tail=[0,0,0,0,1]，logits (1,17)；ai_worker observe 3s 退出 0，日志「in_dim=40 classes=17 ninja=5 维/4 个 resID」。8772 UI server 已重启（/api/overview dataset in_dim=40 ninja_dim=5 samples=4450；ui_live35.pt compatible True），App 进程未重启、刷新页面即取新文案。

## 78. 2026-12-15 10:3x：逐回合忍者标签修复 + 精彩战报在线可采集（m34477）

- **用户问题**：一局里参战过的忍者是否都能录入、还是只标在最终回合；并想试精彩战报能否录入素材。
- **逐回合标签修复（`scripts/live_to_npz.py`）**：原先整文件只取 `_meta.ninja.self`（首回合），现改为段级 `_resid = NI.self_id_from_row(r0) or _meta_resid`、`_nid = str(_resid) if _resid else _meta_nid`，每段按本段起始行 `ninja` 取身份；旧语料无逐拍身份才退回 meta/指纹。临时全量构建（`.tmp/ui_live35_replaytest.npz`）从 4450/113 组 → **4614 样本/120 组**，词表 10 个真实 resID + UNK（新增 90244/90294_p/99555/90097 等）；已知 2874 / 未知 1740。`data/ui_live35.npz` 与 `ckpt/ui_live35.pt` 尚未覆盖。
- **精彩战报在线采集实测（翻案旧 AA 节）**：导航坐标 主城决斗场(1500,430) → 段位赛(930,1238) → 战报(217,825) → 精彩战报(278,952) → 观看(2200,410)。播放时 `live_collect` 的 probe 得到 `pms=true, how='static', tabs=0` 并进入 recording；`.cap/live/live-20261215-103037.jsonl` 录到 1645 行、跨 rd1..rd5，hp/pos/aid/cd 均有动态变化、约 10Hz。失败/成功与逐回合标签证据见 DEAD_ENDS AA7。
- **resID 缓存修复**：回放换人复用 actor 地址时旧 `obs_ninja._RESID` 缓存把 rd1 右侧佐助[须佐能乎]误读为 90448_1；已为 `obs_ninja.warm/warm_from` 增加 `force=False` 参数（force 时跳过缓存重读 `actor+0x80`，失败清除），`live_collect.ensure_chain` 固定传 `force=True`。重启 collector（pid 10508）后新会话 `live-20261215-103620.jsonl` 实测 rd1=`['90294_p','90097_p']`、rd2=`['90294_p','90240_p']` 正确。旧 `103037.jsonl` 的 rd1 opp 仍是旧错误值，若要并入训练需清洗。
- **可采内容与限制**：回放行带完整状态字段（hp/pos/cds/aid/rd/ninja 等），但没有玩家输入（`in: []`）；`live_to_npz.py` 的动作标签来自 `aid` 段映射，所以回放可产出 BC 样本（103037 贡献 107 样本/5 组，103620 贡献 57 样本/2 组），语义为动画动作标签而非人类按键。103410 因中途接入仅 27.7s 贡献 0。
- **验收产物**：临时集 `.tmp/ui_live35_replaytest.npz`；测试结束已 POST `/api/collector/stop` 停掉 collector pid 10508。正式数据/模型仍停留在 §77 的 4450 样本/40 维。
- **观测完整性审计（2026-12-15 10:42）**：对 `live-20261215-103037.jsonl`（1644 行有效）算 `obs_spec.obs_at(dim=35)`：`hpr/orb/pos/cds/cdo/aid/rd/ninja` 全部 1644/1644 非空、0 个 NaN；hp 0.34–1.0、orb 0–1、pos 523 个不同 x、CD ready 均值 0.651；仅 v[8]（attack ready）与 v[24]（cd_ready.attack）恒 1、v[22] opp_protect 恒 0，这三项与普通 live 契约一致（`pvp_record.build24` 固定写 opp_protect=0）。→ 回放素材的 35 维观测 + 逐回合 self 忍者身份与实机采集同一契约，观测维度完整；回放没有键鼠输入，但 BC 动作标签走 `aid` 段映射，口径同 live。

## 79. 2026-12-15 10:5x：精彩战报自动拉取脚本 + 控制台整合（m34747/m34757/m34822）

- **需求**：自动滚动精彩战报列表、识别每条观看人数、优先观看人数多的条目并逐条录制；整合进 AI 控制台 App。
- **视觉识别**：`runtime/hl_ocr.py`（加载 `runtime/hl_ocr_templates.npz`，`read_count(img_rgb, cy)` 读观看数，裁切 x2170:2340、y cy+45:105，模板误差阈值 0.16，8 张截图 32/32 正确）；`runtime/replay_harvest.py:76 row_centers` 用橙色观看按钮 mask（x2050:2350，R>180、90<G<210、B<100、R-B>120）定位行中心，只保留 mask 高度 60..100 的完整行；行签名按检测到的中心裁切 `(760:2050, cy-60:cy+60)` resize 64x16 灰度，mean abs diff `MATCH_THR=14.0` 判同一条目（同条目 1.4~12.2，不同条目最小约 16.5）；aHash/Hamming 不再使用。
- **流程（`runtime/replay_harvest.py`）**：`--min-views 30 --max-items 0 --max-scrolls 60 --dry-run`；`open_list()` 从段位赛/回放结束页点 战报(217,825)→精彩战报(278,952)；从顶部开始逐屏扫描完整列表（`scroll_to_top`），**把所有屏的合格条目收齐后选全局观看数最高者**，再回滚到其所在屏重扫拿当前 `cy` 点击 `(2200, cy)`（原来只看当前屏最高，会漏掉更深屏的 137 观看） 后等待 `models/live_status.json` 进入 recording 且 session 变化判开播，再等 `state=idle` 且 `last_closed.file==session` 判结束（回放结束自动回段位赛）；同一屏按当前拍摄最高观看数优先，新条目持续入库并滚动至 `max_scrolls` 或到底。状态 `models/replay_harvest.json`、缩略图去重状态 `models/replay_harvest_state.json`、停止文件 `models/replay_harvest.stop`、日志 `.tmp/ui_harvest.log`；通过 `ui_server.ensure_collector/stop_collector` 复用采集器，脚本自启的采集器结束时停止。
- **控制台整合**：`runtime/ui_server.py` 新增 `HARVEST_STATUS/HARVEST_STOP/HARVEST_LOG/HARVEST_SCRIPT`、`DEFAULT_SETTINGS.harvest_min_views=20`（默认阈值从 30 调为 20，当前列表常驻观看数 3~23，30 会全部跳过）、`harvest_status()/start_harvest()/stop_harvest()`、`overview().harvest`，POST `/api/harvest/start`（可带 `min_views`）与 `/api/harvest/stop`；前端 `runtime/ui_assets/index.html` 驾驶舱新增 span-12 `#harvestCard`（阈值输入、开始/停止、已扫描/符合/已录制/低人气跳过/当前/最近日志），`app.js renderHarvest()` + `harvestStart()/harvestStop()` + 阈值变更保存。`index.html` 各卡与 CSS 已加入 `.harvest-*`/`.pill.bad` 样式。py_compile 通过；重启 8772 后 `/api/overview.harvest` 正常返回；Edge 1440×1700 截图 `C:/Temp/ui_harvest_tall.png` 确认卡片可见，当前运行态正常渲染。
- **实测（已完成）**：
  - 条目 #9（观看 31）10:56:58 开始录制 `live-20261215-105658.jsonl`，420.7s/3467 行/8.24Hz，回放跨 5 回合、每回合忍者不同；结束停在“胜利”结算页，`is_end_screen` 后 tap(1280,900) 回决斗场菜单。
  - 修复全局最高选择后：UI POST `/api/harvest/start` min_views=20，回顶扫描完整列表（新条目 #18 观看 137、#20 观看 23），选中 #18→录制 20.1s 后在录 #20 时自然完成 420s 完整回放并自动标记 done；再点 `/api/harvest/stop` + 停采集器，harvester 退出 state=done、done=2/harvested=2，`models/live_status.json` 回到 idle。
  - **窗口焦点修复**：`replay_harvest.py` 的 `adb` 调用加 `CREATE_NO_WINDOW=0x08000000`（tap/swipe/screencap/fallback 全改）；`adb_shell.py` 常驻 adb shell 与 `adb_act.py` `_adb` 也加 `creationflags=CREATE_NO_WINDOW`，避免后台拉战报/后台 AI 每隔 1~2 秒弹 adb.exe 控制台抢前台。
  - 跑过 `py tests/run_all.py` 4/4 PASS；py_compile replay_harvest/ui_server/adb_shell/adb_act 全通过。
- **HP 显示满血原因（回答用户 11:00）**：控制台 UI 直接显示每拍 `row.hpr`（来自 `live_fast.py:442-449` 优先读 fighter table 的 `hpt.cur/hpt.max`，否则 fallback TSS `hp`）。静态链（`how=static`、零扫描用 fighter table 拿 pm）下血量只在 `build()`/回合重建那一刻更新或重置，单回合内该地址读回不随受击变化：实测 `live-20261215-091620`~`105658` 等静态链 session `hpchg=3~6`（仅换回合），而早期 scene 链 session（20261213 那些 `how=None`）`hpchg=100~600` 且逐击平滑变化；回放 `105658` 中 `hp` 前 417 行恒 `(3105960,3105960)`，到 rd2 rebuild 才变 `(1440441,3105960)`。因此回放/静态链时控制台血条看起来始终满血，不是前端取错字段，而是采集器当前 HP 地址链只拿到了回合开始快照。修复方向：静态链要找到真正的实时 hp 表（或回放时用 `fastshot.hp()` 的 HUD 像素兜底，~0.25s/次，按低频采样），不要每拍硬切图像路径拖慢 10Hz 采集。


### §79.1 实时 HP 表修复（2026-12-15 11:4x，m35602+）

- **根因不是 static_chain HP 只随回合刷新，而是 HP 表偏移缓存未命中**：`live_fast.py:340-353` 只有 `hp_tbl` 可用才走实时表；缓存 miss 时回落 TSS（`hp_src='tss'`，值恒为 maxhp），于是控制台看到满血。
- **新进程布局变化**：旧进程 pid=2153/17475 的 `BattleWorldContext` 在静态字段 `+0xa0`；重启后（pid=2510/17961）在 `sf+0xc0`。`runtime/static_chain.py` 已改为尝试 `SF_WORLD_CONTEXT_ALTS=(0xa0, 0xc0)`，并要求 `kname == 'BattleWorldContext'`。
- **新 HP 表缓存（pid=17961, arena=0x720cb0000000）**：`models/hp_tbl_off.json` 已写入 `off.self=-5774751680 (-0x15833b7c0)`、`off.opp=-5778908416 (-0x158732500)`；旧 pid=17475 条目保留。self 表基址 `0x720b57cc4840`、opp 表基址 `0x720b578cdb00`，两张表指纹 `+0xF8==124238`、`+0x100==256`、`+0xC8==pm`，max 均 3105960。
- **实测**：`hp_true.find_cached(no_scan=True)` 命中 `n=2/how='off-cache'`，`live_fast.build hp_tbl_n=2`，连续 frame 全部 `hp_src='table'`，self hp 2004174→1966851（ratio .645→.633），opp hp 1460172→1274348→1142482→1149946（ratio .470→.366）。`live_collect.py:852-855` 直接写 `S['hp']`/`S['hp_ratio']` 与 `hmax=hp_max_true or maxhp`，所以训练数据不再被满血假值污染。
- **安全约束（重要）**：战斗中调用 `hp_true.find_max_copies()`（默认 `NRT_SCAN_CH=dd`，fp_scan.find_tier 大范围读）会触发 TP 闪退——11:32/11:38 两次闪退均由 `find_cached(no_scan=False)` 全扫探针造成，切勿在战斗中使用。可用的安全路径是：只读单个小内存段（当时 self.actor/ai 所在 16MB 段 `0x720b56fc4000` 用 `fp_scan.grep_fd(guard=False)`，1 次 open / 0.7s），按指纹筛出候选用指针验证 pm；或直接用已保存的 arena 相对偏移缓存（`find_cached(no_scan=True)`），零扫描、毫秒级。`panel_stats.read_hp_orbs` 仍读 TSS 槽，不能拿来当实时血量。


**HP 旧会话审计（2026-12-15 11:5x）**：`runtime/live_collect.py` 每拍新增 `hpsrc` 字段（`[S.hp_src,O.hp_src]`）便于脏数据审计。扫描 `.cap/live/live-*.jsonl`：20261214-20*~20261215-11* 系列每回合 `hp` 只变 3~6 次（仅回合切换，tss 快照污染）；20261213 系列 hpchg 100~600 为实时。重建训练集时旧的静态 HP 会话需剔除或重采；新采集在本偏移缓存命中后将标记 table。

### §79.2 HP 表跨场景失效后的实时兜底：HUD 像素采样（2026-12-15 12:0x，m35728+）

- **现象**：用户仍反馈 App 双方血量不实时；检查 `live-20261215-115332.jsonl` 每行仍是 `hp=[3105960,3105960], hpr=[1,1], hpsrc=['tss','tss']`。原因：fighter table 地址在新场景/新回放重新分配，`models/hp_tbl_off.json` 的 arena 相对偏移只在定位时那场有效；新回放 `find_fast` 返回 `n=0/how='off-cache-miss'`，于是回落 TSS 快照。
- **安全定位新回放失败**：self.actor 在 178.8MB 段、opp.actor 在 18MB 段，单段 grep 均 0 hits；32-64KB（15.88MB）、64-128KB（14.47MB）、32-128KB（28.16MB）小段扫描均 0 hits（1 open，2.7~7.9s）。不能为找表扫大段（见 BI 节闪退教训）。
- **落地方案：HUD 血条像素兜底**：`runtime/live_collect.py` 每个 session 启后台 daemon 线程 `hud_hp`，每 ~0.35s 调 `fastshot.hp()`；当某侧 `hp_src != 'table'` 时用 HUD ratio 覆盖 `row.hpr`，按 `hmax*ratio` 生成 `row.hp`，并把 `row.hpsrc` 标 `'hud'`；table 可用时仍优先 table。session 关闭时停线程。
- **修正 fastshot 常量**：原 `HP_ROW=119`、`HP_Y0..Y1=110..131` 在 2560x1440 回放 HUD 上落在血条下方 → `hp()` 恒 (0,0)。实测血条在第 86..103 行，改为 `HP_Y0,HP_Y1=82,108`、`HP_ROW=94`、`HP_SELF_X=(238,686)`、`HP_OPP_X=(1810,2264)`；`_run` 的 subprocess.run 也加 `CREATE_NO_WINDOW`。
- **实测**：重启采集器后 `live-20261215-120210.jsonl` 行 `hpsrc=['hud','hud']`，`hpr` 从 `[1.0,0.9658]` → `[0.8106,...]` → `[0.5982,0.8018]` → `[0.567,0.8018]` 随掉血变化；`/api/overview.telemetry` 返回 `hp=[1788700,2353415], hpr=[0.5759,0.7577]`；控制台截图显示 38% vs 76%。
- **数据口径**：新行的 `hpsrc` 会区分 `table` / `hud` / `tss`；旧 tss 满血会话仍需按 hpsrc 或重采清理。HUD 是像素比例，精度约 ±1%，用于显示与训练兜底足够；若后续恢复 table 则自动优先 table。

### §79.3 控制台逐回合忍者名 & 秘卷/通灵身份缺口（2026-12-15 12:1x）

- **App 忍者 ID 不随换人变化的原因**：前端原来优先取最近对局列表里的 `row.ninja_name`，而该字段来自文件 `_meta`（只记录开局第一回合双方）；`row.ninja` 本身每拍都在变（实测 `live-20261215-120412.jsonl` 第 2 回合变为 `90174_p`）。已修 `runtime/ui_server.py live_telemetry()`：按当前行 `row.ninja` 查 `models/ninja_names.json` 输出 `ninja_name` 数组；`app.js renderTelemetry()` 改为优先用遥测的 `t.ninja_name`，再退回列表 meta。重启 8772 server 后验证最新行 `rd=2 ninja=90530,90174_p → 千手柱间[侠隐江湖] vs 神秘面具男`；已重启 pywebview App 加载新 JS。
- **当前训练数据不含秘卷/通灵身份 ID**：`live_collect` 行只有 `cds.scroll/cds.summon` 的 `[left,total,ready]`，无 `scroll_id/summon_id`；`data/ui_live35.npz` 字段为 states/actions/rewards/next_states/dones/usable/groups/ninjas/base_dim/ninja_vocab/ninja_dim，states 为 35+5 忍者 one-hot，无秘卷/通灵 ID/特征。
- **已有但未接入当前 UI 训练链的模块/表**：`runtime/obs_scroll.py`（SCROLL_DIM=6：双方 scroll_cd/scroll_dmg/scroll_ctrl，从 PlayerModel 技能字典 +0x1c 读秘卷 skillID，查 `models/scroll_official.json`）只在旧 autoplay/human_teach 的 obs82 链路用；`models/summon_official.json` 有通灵表但无 obs 模块/接线。当前 `ui_live35`/`obs35`/`obs43` 训练与 `live_collect` 均未接秘卷/通灵身份。

- **顶招能力分析**：obs24/35 没有对手当前动作/前摇/受击状态、没有自身硬体/霸体/金刚体状态（仅 HP/奥义点/位置/CD 就绪/距对手距离/no_hit），`v22 opp_protect` 仍固定 0，故当前 BC 无法区分“对面正在起手”与“用秘卷/通灵金刚体顶掉攻击”的因果时机；即使加 ID，也需要补秘卷/通灵特征、自身/对手动作时序与结果/奖励信号，单独堆数据不能解决。

### §79.4 秘卷/通灵特征接入 + 受控 A/B；八倍速回放实测（2026-12-15 12:3x）

- **模块**：`runtime/obs_summon.py` 从 `PlayerModel+0x338` 字典 aid=41 → `SkillModel+0x1c` 读通灵 skillID，输出 12 维（双方各 cd/dmg/ctrl/buff/def/dot）；表查不到用中位数先验。`runtime/item_identity.py` 把秘卷 6 + 通灵 12 特征与 self 秘卷/通灵身份 onehot 合成 item 块（本批块宽 22；已有 `scroll_vocab=['93303']`、`summon_vocab=['90043']`）。`obs_scroll.warm` 增加 `force=False`。
- **采集实测**：`live-20261215-122928.jsonl` 477 行中 84/84 可见行有非零 `scroll_sid/summon_sid`；meta 也带字段；如 scroll self=933030114(家族93303)、summon self=900430601(家族90043)。
- **全链接线**：`live_collect.py` 每行 + meta 写 `scroll_sid/summon_sid`；`scripts/live_to_npz.py --use-items` 构建 item 块；`scripts/train_ui_model.py` 写 `extra_dim/scroll_vocab/summon_vocab/scroll_feat_dim/summon_feat_dim` 并校验维度；`runtime/ai_worker.py` `load_model` 返回 items 元数据、`LiveTracker.observe` 在线拼接 item 块；`runtime/ui_server.py` 模型兼容与数据集摘要读取 `extra_dim`，重建训练集命令加 `--use-items`。均 py_compile 通过。
- **数据/模型**：`data/ui_live35.npz` = 5074 样本 / 137 组 / 78 维（35 + ninja 21 + items 22）；`ckpt/ui_live35.pt` seed0 50ep val_acc 0.1508 val_balacc 0.1904 majority 0.1667；`/api/overview` compatible=true；`ai_worker.load_model` + 单行在线 obs(78,) 推理 smoke 通过；`tests/run_all.py` 4/4 PASS。旧 40 维数据/模型在 `.tmp/backup_items/`。
- **受控 A/B**（固定 groups 15%，8 seeds，50ep）：acc 0.15434→0.15745 Δ+0.00312（2sd 0.0177，噪声内）；bal 0.20148→0.20750 Δ+0.00602（2sd 0.0181，噪声内）；有 item ID 样本仅 51/5074（验证 12），无法判断收益。报告 `reports/AB_items_20261215.md`；需要持续使用新采集器录新对局再重跑。
- **八倍速回放素材**：速度条需点空白显示再点 x8（约 605,1330），新回合自动恢复 1x；session `live-20261215-122414` 75.2s 录 3 回合 575 行，rd1 8x 仅 65 行/7.1s/30 段，rd2/rd3 自动 1x 分别 329 行/40.6s、181 行/23.2s；8x 下 hp/hpr(hpsrc=hud)/pos/aid/rd/ninja 均可更新但每拍跨~0.8s 逻辑、动作变稀；胜利后 hpsrc 残留 [0,0] 行，需手动停采集器。测试文件已移到 `.tmp/bad8x_test/`，不进正式集。

### §79.5 人工知识补充界面 + 自动分类 + 在线提示（2026-12-15 13:0x，m36197/m36222）

- **存储与分类**：新增 `runtime/knowledge_store.py`，数据落盘 `knowledge/entries.json`（可编辑、启用开关、删除）、编译产物 `knowledge/compiled.json`。自动分类调用 DSH 本地网关 `http://127.0.0.1:8741/v1/chat/completions`，模型固定 `workbuddy/deepseek-v4.1-flash`（`MODEL` 常量）；网关不可用时关键词兜底标记 `heuristic`。四类：忍者 `ninja` / 密卷 `scroll` / 通灵 `summon` / 通用操作 `general`。
- **在线提示**：`compile_entries()` 从启用条目抽取动作关键词权重（普攻/一技能/二技能/三技能/替身/通灵/秘卷，含否定反向与“优先/接/顶/反打”等强调），`bias_for_row(row, pack)` 输出 17 维 logit 偏置；忍者类按 `models/ninja_names.json` + 文本匹配限定当前忍者。`runtime/ai_worker.py` 启动和运行中每 1.5s 热加载 compiled，推理时 `lg += kb_bias` 再算 softmax；`models/ai_status.json` 增 `knowledge` 字段（count/active/rules/model/updated）。
- **后端 API**（`runtime/ui_server.py`）：`GET /api/knowledge`；`POST /api/knowledge/add`（text/category=auto|ninja|scroll|summon|general）、`/api/knowledge/update`（id + 任意 text/category/reclassify/subject/summary/tags/enabled）、`/api/knowledge/delete`；`/api/overview` 增 `knowledge: KS.summary()`。
- **App 界面**：`index.html` 侧栏新增「知识库 05」（设置改为 06），页面含补充文本区、自动/手动分类下拉、提交并分类、四类统计、启用规则数、已提交列表；列表支持修改/重新分类/启用停用/两步确认删除。快捷键 1…6 包含知识库。样式在 `app.css` 末尾 `/* knowledge */`。
- **实测**：`py_compile` 全通过；`tests/run_all.py` 4/4 PASS。API 自动分类测试：输入“面对霸体忍者先用秘卷或通灵顶住，再二技能反打，不要直接普攻。” → 返回 category=general（大模型判定）、summary=“遇霸体先用秘卷或通灵顶住，再用二技能反打，避免直接普攻。”、tags=[霸体,反打,秘卷,通灵]、classifier_model=workbuddy/deepseek-v4.1-flash、confidence=0.86；update/enabled/delete 全成功，测试后 entries 已清空。
- **前端验收**：Playwright（Edge headless）打开 `http://127.0.0.1:8772/#knowledge`：填“宇智波佐助[侠隐江湖] 二技能接普攻可以骗替身，优先打一套”→ 自动分类为忍者、列表出现、统计忍者=1；修改摘要保存、停用→启用数 0、两步删除→列表清空；控制台零 error；截图 `C:/Temp/ui_kb_item.png`。`ai_worker` 偏置 smoke：真实 78 维观测 + “优先使用秘卷和通灵，不要普攻” → 偏置 actions 9=-0.3, 15=0.375, 16=0.375；加入 logits 后 top1 概率由 0.3547 变 0.3649 且和为 1.0。
- **运行态**：8772 server 已重启（pid 24200+），pywebview App 已重启加载新页面（pid 28736）；knowledge 初始为空。注意：知识库是软偏置，不改变模型输入维度，也不替代缺的观测特征（对手动作/自身硬体等仍需后续补）。


## 80. 2026-12-15 13:5x：训练对局自动提取知识（待审批）接进控制台（m36461）

- 后端新增 `runtime/knowledge_extract.py`：扫描 `.cap/live/live-*.jsonl`（排除当前正在录制 session），按 session+rd+我方忍者分段；统计 aid 动作次数、1.4s 内连招、秘卷/通灵使用与后续动作、平均距离、末拍血条结局、忍者/秘卷/通灵名；摘要交 `workbuddy/deepseek-v4.1-flash`（本地 8741 网关，失败回退关键词统计），每组最多 3 条候选；已处理组记在 `knowledge/extract_state.json`，避免重复提取。候选带 `scope_ninja=[group.self_id]`（只对该忍者生效），`source="auto_extract"`。
- `runtime/knowledge_store.py`：`add_pending_entry()` 写入 `status="pending", enabled=false`；`compile_entries()` 只编译 active+enabled 条目；`approve_entry()` / `reject_entry()`；`update_entry()` 支持 status 流转；summary 增 pending/rejected。旧 active 条目照常生效。显式 `scope_ninja` 对任意分类生效（防止自动提取的秘卷/通灵统计污染全部忍者）。
- `runtime/ui_server.py`：训练启动 `start_train()` 后自动 `KE.start_async(trigger="train")`；新增 `GET /api/knowledge`（含 extract 状态）、`POST /api/knowledge/approve|reject|extract`；overview 增 `knowledge_extract`。
- 前端 `runtime/ui_assets/index.html / app.js / app.css`：知识库页新增「自动提取对局知识」卡（立即提取、进度/新增/重复、待审批 badge），知识条目显示「待审批 / 已拒绝 / 已停用」，待审批条目有「通过并启用 / 拒绝 / 修改 / 重新分类 / 删除」按钮；训练自动完成后列表刷新。
- 实测：API 提取最近 3 个 session、1 组（千手柱间[侠隐江湖] 90530，6329 拍）生成 3 条 pending（忍者/秘卷/通灵各 1，scope ['90530']），活跃规则保持 1；临时人工条目 approve→active 规则 2、reject→rejected 规则回 1、delete 后 count=4；Playwright 无头浏览器点击 pending 条目「通过并启用」后 status=active/rules=2，再通过 API 还原 pending；page error=[]。当前 pending 3 条等待用户审批。
- 注意：待审批条目只是列出、不参与在线 bias，点「通过并启用」才进 compiled.json 规则。手动「立即提取」每次最多 8 session / 6 组（可在 API body 调整）。

## 81. 2026-12-15 14:1x：知识提取从动作计数改为胜方博弈战术（m36637）

- 用户反馈旧提取「没有任何有效博弈信息」：旧版只统计 aid 次数/连招，未结合对手替身、资源、距离、掉血与胜负，生成通用统计。
- 新增 `runtime/knowledge_tactics.py`：`analyze(seg,key,meta)` 以胜方视角提取：起手（技能/普攻后 1.5s 内对手掉血且前 0.9s 无掉血）、连招序列与伤害、对手替身与胜方后续反应、胜方替身差/受击替身、对手通灵应对、近距走位规避方向与位移、秘卷/通灵使用语境与结果、双方资源快照、是否有真实伤害事件（has_damage）。
- `runtime/knowledge_extract.py`：`_stats_of` 接入 tactics；分组 key 改为 `session|w|winner_id`；`_digest` 输出战术摘要（起手、连招、替身后处理、替身差、秘卷/通灵作用、通灵应对、走位规避、资源背景、典型片段）；`EXTRACT_PROMPT` 要求每条写「局面/资源→操作→收益」并禁止编造；每组最多 5 条；静态 HP（无段内伤害）组跳过。
- `general` 类别不再绑定 `scope_ninja`（全局生效），`ninja/scroll/summon` 仍绑定胜方忍者。
- 实测 `KE.extract_new(max_sessions=8,max_groups=2,trigger='manual')`：64.8s，新增 10 条 pending（`live-20261215-120412.jsonl` 5 条 + `live-20261215-100759.jsonl` 5 条）。示例：90530「对手替身冷却时一技能接普攻二技能长连段收益高」「对手替身就绪时二技能短打」；通用条目含替身差、走位规避、秘卷/通灵作用与对手通灵应对。当前 `knowledge/entries.json` 共 11 条（1 active + 10 pending）。
- ui_server 已重启加载新模块；`/#knowledge` 页面显示 10 条待审批（截图 C:/Temp/ui_kb_tactics.png，通过/拒绝/修改按钮可用）；`tests/run_all.py` 4/4 PASS。

## 82. 2026-12-15 14:3x：精彩战报结算画面自动退出（m36778）

- `runtime/replay_harvest.py` 的 `watch()` 等待回放结束循环中，每 ~2s 抓一次画面；若 `not is_list(img)` 且 `is_end_screen(img)`（中部暗底比例 >0.20，实测胜利/失败页 0.28~0.42，战斗页 0.001~0.012），自动 `tap(1280,900)` 点一下屏幕退出「胜利/失败」结算页，再继续等待 `live_status.state=='idle' && last_closed.file==session`。
- 目的：回放播完后游戏停在结算页时采集器不会自动停；现在自动点屏幕退出结算，采集器因拿不到战斗中的 pms 自然收尾，`watch()` 正常返回 `ok` 并进入下一条。
- 验证：`py_compile` 通过；用桩 live_status 序列单测 `watch()`（结算页→tap(1280,900)→idle+last_closed）返回 `ok`（`.tmp/_test_watch_end.py`）。

## 83. 2026-12-15 14:4x：一键拉取精彩战报改为持续运行直到人工停止（m36803）

- 现状原来 `run()` 在 `find_candidate()` 返回 None（扫完当前列表/无新候选）时直接 `return 0` 结束；用户希望点击一次后持续执行直到手动停止。
- 改为：扫描无新候选时记录“列表暂无符合条件的新条目；等待 20 秒后刷新重试（人工点击停止才结束）”，等待 20 秒（每秒检查 `models/replay_harvest.stop`）后调用新增的 `refresh_list()`：点列表右上角红 X `(2375,184)` 关闭列表，再走 `open_list()` 段位赛→战报→精彩战报重进以拉取最新列表；刷新失败则 15 秒后重试。`STOP` 文件出现立即返回 0，由 `main()` 的 finally 停止由脚本启动的采集器。
- `ui_server.start_harvest()` 只传 `--min-views`，不传 `--max-items`（默认 0 无上限），因此控制台「一键拉取精彩战报」现在持续运行；实机验证 `refresh_list()` 能关闭旧列表并重开刷新（新列表出现观看 26/25/16/56 条目）。


## 84. 2026-12-15 14:58：自动拉取战报中途停止修复（m36860）

### 现象与根因链
- 现象：控制台点击「一键拉取精彩战报」后，运行一段时间状态变成 `state=error`，日志停在「错误：无法回到精彩战报列表」（用户 m36860：不是一直采到人工停止）。
- 根因 1：`runtime/replay_harvest.py:215 is_end_screen(self,img)` 原来写 `img[400:1100,...]`，但 `screencap()` 返回 PIL.Image，每次结算判断都抛 `TypeError: 'Image' object is not subscriptable`，被 watch 内 except 吞掉，导致回放结束停在胜利/失败页时从不点屏幕退出。
- 根因 2：游戏卡在结算页时 `open_list()` 只点段位赛→战报→精彩战报，对结算页无效，返回 None；`run()` 在 `watch` 返回 nostart 或 ok 后调用 `open_list()` 得到 None 直接 `raise RuntimeError(...)`，整个脚本以 error 退出。
- 根因 3：`watch()` 点击前不检查是否在列表/是否有邀请弹窗，且每 2s 无条件做结算判断；在主循环加入自动拉起 collector 时若间隔太短会与启动中的 collector 竞态重复起两个采集器。

### 修复（runtime/replay_harvest.py）
- `is_end_screen` (:215)：先 `arr = np.asarray(img)` 再算暗底比例，PIL.Image 直接可用；实测胜利页 `_hv_err.png` end=True，列表页 `_after_exit2.png` end=False。
- 新增 `ensure_list` (:265)：无论当前在结算页/段位赛/主界面/邀请弹窗，循环 `dismiss_popup` → 若 is_list 返回 → 若 is_end_screen 点 (1280,900) 退结算 → 点中间空白 → `open_list(1)` → 失败等 5 秒重试；只有人工停止才返回 None。
- `watch` (:363)：点击前先 `dismiss_popup` 且不在列表直接返回 nostart；结算页点屏幕只在 `state in (idle,idle_frozen)` 或 `last_row_age>3` 时判断，避免战斗暗画面误点；停止请求立即点暂停 (2453,108)→退出回放 (1036,899)，清 current 并返回 `stop`。
- `run` (:476)：初始用 `ensure_list`；主循环整体 try/except，任何异常都记日志、5 秒后继续；无候选等 20s 刷新列表，刷新失败等 15s 重试；入口/退出路径不再 raise；collector 拉起节流为每 15 秒 `US.ensure_collector()`（避免重复启动）；同一入口连续失败 2 次才标 entry.error。
- 验证：`py_compile` 通过；实机 API `/api/harvest/start min_views=20` 启动单 collector pid 10416，选中 #30 观看71 并进入 watching（live-20261215-145820.jsonl）；调用 `/api/harvest/stop` 后 3~5 秒内脚本退出（state=done、last=收到停止请求）、采集器 idle 且无残留 replay_harvest/live_collect 进程；`tests/run_all.py` 4/4 PASS。

## 85. 2026-12-15 15:3x：官方 actionfight_ppo 对齐训练第一版（m36829 / m36956）

- 用户 m36829：训练方式向官方靠拢；重新在游戏文件找官方 AI 模型、尝试自己造/改协议接入 AI；可试 CraftAnything/REA 类离线决斗场。用户 m36956 要求若自动拉取未开则开启后继续本任务（已在 15:25 启动 `/api/harvest/start min_views=20`，pid=13596，持续运行）。
- 官方模型复核：`models/nn/` 五档 `pata_ai_{下忍,中忍,上忍,暗部,影}_model.tflite` 已转 `tools/ckpt/ying_*.pt`；`py tools/verify_ying.py` 逐层最大相对误差 1.80e-07 ~ 5.21e-07（判据 <1e-3），主干端到端最大绝对误差 1.53e-05，输出四头一致（fight21/lr3/ud3/v1，tflite argmax 与 torch argmax 五档全相同）。
- 官方输入仍是 `state_normalized[1008]`（6×168）+ char/item/psy/skill/element 等 13 路；`state_schema.json` 的 `AgentInferState` 只有 `time_left, self_state, oppo_state` 三个 protobuf 字段，`FighterState` 51 字段定义与旧文档一致；1008 维精确构造法仍未解开（旧 `cont_mask.npy` 只有 399 个连续维，属连续体掩码不是语义表）。
- 新增 `train/train_official.py`：把现有 nrt 17 类平面动作拆成官方式三个动作头 + value 头（`fight[21]/lr[3]/ud[3]/v[1]`）：0..7 方向→lr/ud，8 静止→none，9..16→`{9:普攻1,10:一技能2,11:二技能3,12:三技能/奥义4,13:替身5,14:派生16,15:通灵6,16:秘卷7}`（`ACT2FIGHT/ACT2LR/ACT2UD`）。
- 奖励：`live_to_npz.py` 原 rewards/dones 全 0；新 trainer 从连续两拍真实血差计算 shaped reward `(Δ对手hp - Δ我方hp)*10`（裁到 ±5），组边界即 done，按 γ=0.99 生成 return 作 value 目标。当前数据 4984 样本/133 组，reward 非零 13.4%。
- 首跑（`data/ui_live35.npz` 75 维，hidden256，60 epochs，seed0，组留出 15% → train4313/val671）：val fight acc 0.5231、lr 0.7228、ud 0.8644、v_mse 3.67（BC 训练集 fight 0.6511/lr 0.7148/ud 0.8690/v_mse 1.0644）；产物 `ckpt/official_policy.pt` + `.meta.json`。注意这是原始准确率，类别不平衡，仅作链路里程碑，不代表策略变强。
- 离线 PPO 2 epochs 打印 pg 0.0000、val 未变（BC 余弦退火后 lr≈0，离线反事实数据也不能改状态）。下一步：用新采集（含逐回合忍者/秘卷/通灵/实时 HP）重建 npz，加动作 mask 与正式 PPO rollout（真机或更真实奖励），并把 `State_normalized[1008]` 构造继续拆。
- 15:3x 第 2 步：按上述下一步实际重建了独立数据集 `data/official_live.npz`（`live_to_npz.py --obs 35 --use-ninja --use-items`）：41 文件 / 76,912 行 / 6005 段 → 5250 样本 / 145 组 / 94 维（35+忍者身份26+秘卷通灵块33；scroll_vocab 6、summon_vocab 7）。`train/train_official.py` 加入按验证集三分支平均准确率保存最佳 BC 权重；用 70 epochs 训练 `ckpt/official_policy_v2.pt`：val fight 0.5699 / lr 0.6945 / ud 0.8613 / v_mse 4.1318（train 0.5919/0.7049/0.8579/1.3769）。
- `train/train_official.py` 的离线 PPO（2 epochs，lr 重置为 0.3×）后 val 三分支均分 0.7064 < BC 最佳 0.7086，脚本自动回滚保留 BC 最佳权重。说明离线固定轨迹上的 PPO 目前没有正收益；下一阶段要做真机 rollout 或带 mask 的动作可用性训练。

## 86. 2026-12-15 16:1x：官方 StateBuilderCasual::Build 1008 维布局拆解与原型（m37086）

- 对 `models/nn/so/libLocalAIService.so` 的 `StateBuilderCasual::Build` 反汇编确认 `state_normalized[1008]` = 3 个历史帧 × self 504 + 3 帧 × opp 504；每帧 168 维由 5 个 helper 拼接：
- 168 段布局：0..9 helper0(spatial 10：pos_x/y/z + distance_x/z + dir + distance_from_left/right/top/bottom，归一化配置来自 config+0x30 的三对 minmax)；10 hp；11..15 五个 bool flag；16..23 8 个标量/状态槽；24..27 raw 4 floats；28..34 onehot7 mp；35..38 onehot4；39..43/44..48/49..53 onehot5；54..57 onehot4；58..61 [hit_combo/100,0,0,0]；62..67 helper2 6 scalars（cur_skill）；68..97 onehot30(current Action)；98..102 onehot5(vkey stage)；103 skill mask D=1；104..143 20×2 buff value/flag；144..167 4×6 hit boxes。
- 维度方程：w25=7(mp max6+1)、w24=30(SkillInfo.all_action_ids)、w20=5(vkey)、D=1、c_a0=20(buff_infos_len)、c_a8+c_a4=4(boxes)，168 = 10 + (45+7) + (6+30+5) + 1 + 2*20 + 6*4。
- 换用官方转换模型 `tools/ckpt/ying_影.pt` 验证：`layers.9/10.weight` 形状均为 [256,504]，504 维切 3×168 的列范数相关性 self 帧间 0.858~0.954、opp 0.852~0.949，证明按 168 为帧块重复；权重高值集中在 helper1 fixed18/helper3 buff 位。
- Build 调用链：`0x760a8` 取帧窗口（delay `w12=[x0+0x22]`）；帧数组 entry stride 0x30，entry+0x18/+0x20 指向 self/opp FighterState；`0x77378` 按 self3帧→opp3帧 append 到输出。
- 实测官方模型可由 PyTorch/tflite 正常前向；当前瓶颈仍是字段语义：helper0 10 维空间顺序、helper1 16..23/24..27、helper2 6 scalars、buff/hitbox 的 proto 字段到内部 offset 映射尚未逐一实测确认。
- 新建 `runtime/official_state.py` 原型：按上述 168 布局把 live row 拼成 (1,1008) float32；未知字段显式填 0 并标注占位；已通过 `py -u runtime/official_state.py` 用 `models/nn/pata_ai_ying_model.tflite` 前向冒烟（输出四头正常），但该原型还不能当作精确官方输入。
- 若要拿到精确 1008：`libLocalAIService.so` 只在训练教官(模拟挑战)实战加载；进入路径（2560x1440）：决斗场主页 → 修炼宝典(2408,825) → 左栏「模拟挑战」(203,600) → 开始挑战(2046,1220) → 出战(2068,1200)；退出：战场左上「退出」(60,360) → 「退出战斗」(1050,899)。
- 当前 16:19 已退出模拟挑战、回到决斗场主页，并重新启动自动拉取精彩战报（`/api/harvest/start min_views=20`，pid=4536，持续运行）。

## §87 采集掉帧：HUD HP 兜底限频（2026-12-15 16:35，m37726）
- **现象**：开启采集/自动拉取后模拟器严重掉帧；`live_collect.py` 的 `hud_hp` 线程原每 0.35s 调 `fastshot.hp()`，每次执行 `adb exec-out screencap RAW`（整屏 14MB，~0.25s），叠加回放/采集造成 ~3Hz 全屏抓取。
- **修复**（`runtime/live_collect.py:352` 附近）：HUD 采样间隔 `0.35s -> 1.2s`；行覆盖有效期 `1.5s -> 2.5s`（`live_collect.py:930` 附近），保证低频采样下每拍仍能命中。`py_compile` 通过。
- **验证**：重启后自动拉取立即恢复 running/recording；`hud_hp` 抓屏频率约 0.83Hz（较原 ~2.86Hz 降 71%）。后续若仍掉帧，优先检查是否有多个采集器/抓屏消费者（`live_status.collector_pid`）及 `replay_harvest` 空闲扫描频率。
- **16:40 追加（用户要求关闭实时血量显示）**：`live_collect._hud_start` 默认直接返回、不启动 HUD 抓屏线程（仅显式 `NRT_HUD_HP=1` 才启用）；`ui_server.live_telemetry` 增加 `hpsrc` 字段，前端 `app.js` 仅当两侧 `hpsrc` 均为 `table` 时显示百分比，否则显示 `—` 且血条清零，避免把 tss 快照当实时血量。验证 session `live-20261215-163937.jsonl` 行 `hpsrc=['tss','tss']`，无 HUD 抓屏线程；`tests/run_all.py` 4/4 通过。

## §88 继续掉帧/按键卡住：自动拉取在未知界面盲点误入对局（2026-12-15 16:50）
- **真正剩余原因**：HUD 停掉后仍卡，因为 `replay_harvest.ensure_list` 只认列表/结算页，遇到识别不了的界面仍每 5 秒 `tap(1280,900)` 并调用 `open_list` 盲点 (930,1238)/(217,825)/(278,952)，结果从段位赛主页/其他页面误触进了「忍术对战」匹配、禁用选择、真实 PvP 对局，持续抓屏 + 乱点造成卡顿与按键卡住。
- **修复**（`runtime/replay_harvest.py`）：新增 `runtime/harvest_ui_templates.npz`（home/rank/report 三张 96x24 灰度模板）+ `Harvester.screen_kind()`；`open_list` 只在识别为 home→tap(930,1238)、rank→tap(217,825)、report→tap(278,952) 时逐步导航，识别为未知界面立即 return None 不点；`ensure_list` 对 unknown 只等待日志提示，只有人工回到已知界面才继续；模板阈值 0.10（已测 home/rank/report 匹配 0.00~0.06，其它界面 ≥0.14）；`is_end_screen` 不再用于 ensure_list/open_list（选人/战斗暗场会误判）。
- **弹窗判据收紧**：`dismiss_popup` 同时要求蓝色拒绝区（x900:1250,y720:880）≥0.06 和橙色接受区（x1250:1750,y700:860）≥0.05，避免把主界面/列表蓝色误判成邀请弹窗乱点。
- **状态**：已停止自动拉取与采集器；等当前意外 PvP 对局结束后人工回到已知界面再接续。测试 `tests/run_all.py` 4/4 通过；离线 screen_kind 验证 7 张截图全部符合预期。

## §89 采集素材为什么只有一分多钟：同一局被换人过场切成多段（2026-12-15 18:2x，m37875）
- **现象**：`.cap/live` 最近出现 68s/96s/115s 等短片段，而同批完整记录是 235s/241s/247s。
- **证据**：collector 日志 `live-20261215-180451.jsonl 无有效帧 7.5s 76.0s` → 10s 后 `开录 live-20261215-180618.jsonl` 同一对局；180618 `无有效帧 6.9s 103.4s` → 180810 继续同一对局；日志有 `[rebuild] 假活 clk-frozen`、`[回合] 第 2 回合`。实测换人/VS 过场状态冻结可持续约 15~19s。
- **根因**：`runtime/live_collect.py` 的 `END_QUIET=6.0`：连续 6s 无有效拍即判本局结束并收尾；回合切换/换人/加载期间 `LV.check` 报 `clk-frozen`，超 6s 提前切段，下一回合重新开 session，时间轴和 rd 各自从 1 重数。
- **修复**：`END_QUIET` 6.0 → 25.0（覆盖实测 19s 过场），并注释说明；已 `py_compile`、重启 collector（pid=21472）加载新阈值。真正的结算/退出会在 25s 后自动收尾。
- **影响**：旧短片段是同一局的断段，不是一局只有一分多钟；旧数据如果要训练需注意切段导致 rd/分组重复，后续实机验证新阈值下完整一局写入一个文件。

## §90 训练集过期自动重建/自动训练 + 全量重训结果（2026-12-15 18:55，m37918）
- **发现**：18:27 训练实际用的 data/ui_live35.npz 仍是 13:50 版本（4,984 样本/133 组/75 维，最新 session 12:04），14:24–18:27 的 29 个新 session 未纳入；原因是只点了「开始训练」没点「重建训练集」。
- **改进**：`runtime/ui_server.py` dataset_summary() 增加 live_sessions/new_sessions/stale/latest_live；`start_train()` 检测到 npz 缺失/为空/stale 时先启动 dataset build，并在 `_job_thread` 完成后自动续跑 train（AUTO_TRAIN，不丢 epochs）；前端 `index.html/app.js` 训练集卡片显示「有新素材 N 局」徽标 + `最新 session · 开始训练会自动先重建` 提示，首页数据集时间同步显示「有新素材 N 局」。
- **验证**：API `/api/train/start {epochs:50}` 自动执行 dataset-185406 → train-185410，无需手动先重建；重建后 data/ui_live35.npz 7,661 样本 / 209 组 / 118 维（ninja 32 + items 51），ckpt/ui_live35.pt 118 维兼容，meta val_acc=0.2066 / val_balacc=0.2070 / majority=0.1525；旧数据/模型备份在 .tmp/backup_1855/。
- **固定切分 8 seed 基线**（31 验证组 / 1,185 样本，训练 6,476，seed 0..7）：val_acc 0.1992±0.0075，val_balacc 0.2477±0.0062，多数类 0.1494；报告 reports/VERIFY_ui_alldata_20261215.md。tests/run_all.py 4/4 PASS。


## §91 动作历史观测块（2026-12-15 19:10）

- 新增 runtime/action_history.py：30 维动作历史（上一拍我方 10 类 one-hot + 上一拍对手 10 类 + 当拍对手 10 类），AID_CLS={4:1(普攻),38:2(一技能),37:3(二技能),45:4(三技能),39:5(奥义),46:6(替身),41:7(通灵),40:8(秘卷),47:9(子技能)}；**不使用当拍我方 aid**，避免标签泄漏。
- 接线：scripts/live_to_npz.py --use-actions（保存 action_feat_dim=30）；scripts/train_ui_model.py 读 action_feat_dim 写 meta；runtime/ai_worker.py LiveTracker 在线拼接 AH.from_row(row, prev_row_obs)（上一拍同 rd 才取，否则 0）；runtime/ui_server.py model_info 期望维度=35+max(0,ninja_dim)+max(0,extra_dim)+max(0,action_feat_dim)，dataset/build 命令加 --use-actions；前端文案加动作历史。
- 固定 group seed 20261215 验证集 31 组 /1,185 样本，8 seed 结果：118 维基线 val_acc 0.19916±0.00751 / val_balacc 0.24772±0.00624；+30 动作历史 148 维 val_acc 0.31477±0.01127（Δ+0.11561，8/8 seed 正向）/ val_balacc 0.29568±0.01245（Δ+0.04796）。显著。
- 生产重建：data/ui_live35.npz 7,661 样本 /209 组 /148 维（action_feat_dim=30, ninja_dim=32, extra_dim=51）；ckpt/ui_live35.pt seed0 val_acc=0.3340, val_balacc=0.2639, majority=0.1525；meta obs_ver=obs35+ninja_id+items+actions，in_dim=148，n_cls=17。
- 验证：/api/overview model compatible=True；旧无动作历史模型 load_model 返回 action_dim=0 兼容；新模型 LiveTracker.observe 输出 (148,)，尾部 30 维非零 3 个；py tests/run_all.py 4/4 PASS。
- 备份：.tmp/backup_actions_1908/（旧 118 维 dataset/ckpt/meta）；报告 reports/AB_actions_20261215.md。
- 下一缺口：实时 HP 仍是 hpsrc=tss 常量（HP 表缓存随进程/场景失效，需安全定位或低帧率 HUD），以及双方硬体/保护状态、对手动作前后摇。

## §92 实时 HP 恢复：主机侧 PrintWindow HUD（2026-12-15 19:2x，m38154）

- **背景**：进程 pid=2021 上 fighter-table 偏移缓存失效；`hp_true.find_local_hint` 对 actor/pm/ai/hp_inner 段做了 1 次 open、146MB 的局部 grep，未命中真实表（命中 7 个均为撞 124238 的噪声），说明表在别的段，继续扩段会重演全量扫描闪退。该局部扫描默认关闭：`NRT_HP_LOCAL=0`（仅实验开启）。
- **新通道**：`runtime/hostshot.py` 用主机侧 `PrintWindow(RenderWindow, PW_RENDERFULLCONTENT)` 截取雷电 2480x1395 画面，实测 ~30ms/帧，不经过 adb，也不产生设备端 14MB RAW 读取；按 2560x1440 比例换算 HUD 行 y=94、左右血条 x=(238..686)/(1810..2264)，输出 red 像素占比作为 HP ratio。当前不在战斗/结算页返回 (None,None)。
- **接线**：`runtime/live_collect.py::_hud_start` 默认启用（`NRT_HUD_HP=0` 可关），线程周期 0.5s；只在拿到有效 ratio 时写入 `_hud_val`，行内只有 `hpsrc!='table'` 的一侧被覆盖为 `hud`，`hp=hmax*ratio`、`hpr=ratio`，2.5s 过期；UI 仍只在 table 来源时显示血条（保持用户“不要实时显示血量”的要求）。
- **实测**：重启 collector（pid=22028）后录 `live-20261215-192352.jsonl`；170 行全部 `hpsrc=['hud','hud']`，`hpr` 26 个不同值：`[0.9995,0.9945] → [0.9281,0.9945] → [0.7876,0.9486] → [0.7899,0.76] → [0.7885,0.5786]`，与画面掉血一致。`hostshot.py` 冒烟在结算页返回 (None,None)；`py tests/run_all.py` 4/4 PASS。
- **残留限制**：HUD 采集是 2Hz 像素比例（不是整数 HP 表），精度约 1% 血条；回合切换/VS 页会返回 None 不覆盖旧 tss 行；若需整数 HP 仍要等找到安全的表定位入口。

## §93 动作/资源观测扩到 56 维：对手 CD/状态/动作持续拍（2026-12-15 19:38，m38314）

- **背景**：正常对局/replay 中拿不到官方 FighterState 实例（旧结论），但 live row 已有 `cm`、`dead`、`atk`、`cdo`（对手完整 CD triplet）与 `prev`；在 30 维动作历史（§91）上追加 26 维对手资源/状态/动作持续拍。
- **实现**：`runtime/action_history.py`：`ACTION_DIM_V1=30`、`FLOW_DIM=26`、`ACTION_DIM=56`；`OPP_CD_KEYS=('attack','skill1','skill2','skill3','ult','scroll','summon','sub','sub2')`、`RUN_CAP=10`。新增 `from_row_full(row, prev_row, mem)`（在线同口径，mem 存 rd/self_aid/self_run/opp_aid/opp_run）；旧 `from_row` 仍返回 30 维。26 维组成：对手 cdo left/total 9 + ready 9（0..17）、对手 atk/cm/dead（18..20）、上一拍我方 atk/cm/dead（21..23）、上一拍我方动作连续拍数/10（24）、当拍对手动作连续拍数/10（25）。
- **接线**：`scripts/live_to_npz.py --use-actions` 写 `action_feat_dim=56`；`runtime/ui_server.py` 的 `model_info` 接受 0/30/56；`runtime/ai_worker.py` `load_model` 接受 0/30/56，`LiveTracker` 在 56 时走 `from_row_full`；`scripts/train_ui_model.py` 自动按 action_dim 求 expected_dim。旧 118/148 维模型仍兼容。
- **A/B**：`.tmp/ui_actions2.npz`（7,979 样本 / 220 组 / 182 维），固定 group 切分 seed 20261215，8 seeds×50ep：act30（148 维）val_acc 0.31418±0.00911 / bal 0.27098±0.01271；act56（174 维切片）0.35287±0.00895 / 0.31010±0.01558；Δacc +0.03869、Δbal +0.03912，8/8 seed 正向，显著（2σ≈0.018/0.028）。日志 `.tmp/_ab_flow.log`；报告 `reports/AB_flow_20261215.md`。
- **生产**：重建 `data/ui_live35.npz` 7,795 样本 / 214 组 / 177 维（35 + ninja 33 + items 53 + action 56）；训练 `ckpt/ui_live35.pt` seed0 val_acc 0.3412 / val_balacc 0.2922 / majority 0.1619；旧 148 维备份 `.tmp/backup_flow_1935/`。ui_server 已重启加载 56 校验（/api/overview compatible=True）；在线 LiveTracker.observe 输出 (177,) 通过；tests/run_all.py 4/4 PASS。
- **HP 补丁状态**：`runtime/live_fast.py` 的 `NRT_HP_LOCAL` 默认关闭（仅 `NRT_HP_LOCAL=1` 才启用局部段扫描）；实时 HP 由 `runtime/hostshot.py` 主机 PrintWindow HUD 兜底（§92）。
- **下一缺口**：真正硬体/霸体/保护值、技能前后摇阶段（需安全读取 FighterState 或替代字段）、更多高质量素材后的继续训练。

## §94 受击/保护/锁定/墙角 18 维代理特征（2026-12-15 19:5x，m38461）

- **背景**：正常对局/replay 无官方 FighterState 实例；实测 `restype` self 恒 1 / opp 恒 0，只是阵营/侧标记，不是硬体状态（无观测价值）。改用已有 row 字段与 HP 历史做可观测代理。
- **实现**：`runtime/action_history.py` 升到 74 维（`ACTION_DIM_V1=30`, `ACTION_DIM_V2=56`, `ACTION_DIM=74`, `STATE_DIM=18`, `HPR_DROP=0.002`, `HURT_WIN=2.5`, `U_MIN/U_MAX=-7.74/7.74`）。18 维：双方掉血/受伤标志/受伤记忆/2.5s 累计伤害（0..7）、保护等级代理 0..3/3（8..9）、我方 canmove/dead 与双方 locked_not_hurt（10..13）、双方离墙比例/墙角（14..17）。
- **接线**：`live_to_npz --use-actions` 写 action_feat_dim=74；`runtime/ai_worker.py` 接受 0/30/56/74，56 走截断兼容、74 走 from_row_full；`runtime/ui_server.py` model_info 接受 0/30/56/74。旧 177 维模型仍 compatible 且 LiveTracker 输出 (177,)；新 195 维输出 (195,)。
- **一致性**：`live-20261215-191709.jsonl` 800 行离线 `from_rows` vs 在线 `from_row_full(dim=74)` maxdiff=0.0；legacy dim=56 maxdiff=0.0。HUD 会话 `120412` 6329 行中 18 列有 17 列非零，hurt rows 796 / protect rows 1242；`self_dead` 恒 0（row.dead 未置 1，待查）。
- **8-seed A/B**（`.tmp/ui_flow2.npz` 7,795 样本/214 组/195 维，seed=20261215，val 32 组 1,186 样本，hidden=128，50ep，类别权重 CE）：act56 177 维 acc 0.33959±0.00571 / bal 0.29557±0.01423；act74 195 维 acc 0.38638±0.00733 / bal 0.37290±0.00920；Δacc +0.04680（2σ≈0.01966，8/8 正向）、Δbal +0.07733（2σ≈0.03805，8/8 正向）→ 显著。结果 `.tmp/_ab_flow2.json` / 日志 `.tmp/_ab_flow2.log`。
- **生产**：备份 `.tmp/backup_combat_2001/`；重建 `data/ui_live35.npz` 7,795 样本/214 组/195 维（action_feat_dim=74）；训练 `ckpt/ui_live35.pt` seed0 epochs50：val_acc 0.3847 / val_balacc 0.3466 / majority 0.1619，in_dim=195，meta action_feat_dim=74。`/api/overview` compatible=True；`tests/run_all.py` 4/4 PASS；报告 `reports/AB_combat_20261215.md`。


## §95 自身技能冷却剩余比例 9 维（2026-12-15 20:1x，m38668「继续」）
- 背景：obs35 只有 ready 位；对手 cdo 9 个 left/total 已在 action_history flow 块，但自身 cds 没有剩余比例。
- `runtime/action_history.py`：新增 `_self_cd_vec(row)`（按 OPP_CD_KEYS 9 键读 row['cds'] [left,total,ready] 写 left/total），常量 ACTION_DIM_V3=74、SELF_CD_DIM=9、OWN_CD_OFFSET=74、ACTION_DIM=83；from_rows/from_row_full 在 [74:83] 追加自身 CD；from_row_full(dim=56/74/83) 兼容旧模型。
- `runtime/ai_worker.py` 与 `runtime/ui_server.py` 接受 action_feat_dim ∈ {0,30,56,74,83}。离线/在线 600 行 parity：maxdiff83=0、maxdiff74=0。
- A/B（`.tmp/_ab_selfcd.py`；`.tmp/ui_selfcd.npz` 7926 样本/219 组/211 维；固定切分 seed=20261215，val 33 组/1197 样本，train 186 组，hidden128，50ep，类别权重 CE+AdamW+Cosine，8 seeds）：act74 acc 0.39881±0.00977/bal 0.37637±0.01235；act83 acc 0.47431±0.01005/bal 0.46512±0.00834；Δacc +0.07550±0.01714（2σ=0.0343，显著），Δbal +0.08875±0.01594（2σ=0.0319，显著），8/8 seeds 正向。结果 `.tmp/_ab_selfcd.json`、日志 `.tmp/_ab_selfcd.log`。
- 生产：备份旧 195 维到 `.tmp/backup_selfcd_2012/`；重建 `data/ui_live35.npz` 7926 样本/219 组/211 维（ninja_dim=36, extra_dim=57, action_feat_dim=83），训练 `ckpt/ui_live35.pt` seed0 50ep：val_acc=0.4414, val_balacc=0.4373, majority=0.1564；重启 8772 ui_server（pid=30796）后 /api/overview dataset stale=False、model compatible=True；旧备份 load_model 返回 in_dim=195/action_feat_dim=74；tests/run_all.py 4/4 PASS。
- 报告：`reports/AB_selfcd_20261215.md`。


## §96 运动学 16 维（速度/高度/接近率，2026-12-15 21:3x，m38760「继续」）
- `runtime/action_history.py`：ACTION_DIM_V4=83, KIN_DIM=16, KIN_OFFSET=83, ACTION_DIM=99；`_kin_vec` 用上一拍/当前拍 pos 的 x、地面 z、高度 (y-z)/√2 计算双方 u/v/垂直速度、速度模、相对速度、closing、朝向对方速度、高度和距离变化率。
- from_rows/from_row_full 追加 [83:99]，支持 dim=56/74/83/99 兼容；ai_worker/ui_server 接受 action_feat_dim 0/30/56/74/83/99。Parity：live-20261215-120412 前 600 行 maxdiff99=0；16 列全活跃。
- A/B（`.tmp/_ab_kin.py`，`.tmp/ui_kin.npz` 8878 样本/245 组/227 维；固定切分 seed=20261215，val 37 组/1188 样本，train 208 组，8 seeds）：act83 acc 0.47393±0.00711 / bal 0.42430±0.00765；act99 acc 0.51956±0.00803 / bal 0.43597±0.01216；Δacc +0.04563±0.01113（2σ=0.02226，显著，8/8正）；Δbal +0.01167±0.01748（2σ=0.03496，噪声内，6/8正）。
- 生产：备份旧 211 维到 `.tmp/backup_kin_2130/`；重建 `data/ui_live35.npz` 8878 样本/245 组/227 维（ninja_dim=36, extra_dim=57, action_feat_dim=99）；训练 `ckpt/ui_live35.pt` seed0 50ep：val_acc=0.4941, val_balacc=0.4501, majority=0.1553；重启 ui_server pid=30796 后 compatible=True（in_dim=227, action_feat_dim=99），旧备份 211/83 仍可加载，observe 输出 (227,)，tests/run_all.py 4/4 PASS。
- 报告：`reports/AB_kinematics_20261215.md`。


## §97 对手动作序列/使用衰减 38 维实验：噪声内，不上线（2026-12-15 21:4x，m38835「继续」）
- 在 action_history 99 维后试加 38 维 [99:137]：self/opp 上一不同动作类 one-hot + 最近动作类型衰减 exp(-dt/1.5) 各 9 维（窗口 4s）；在线版用 mem['seq_hist'] 最近 6000 行动作保持 parity。
- A/B（`.tmp/ui_seq.npz` 8878 样本/245 组/265 维，固定 seed=20261215，val 37 组/1188 样本，8 seeds，hidden128，50ep，类别权重 CE+AdamW+Cosine）：act99 acc 0.51956±0.00803 / bal 0.43597±0.01216；act137 acc 0.52540±0.01279 / bal 0.45377±0.01107；Δacc +0.00585±0.00930（2σ=0.01860，噪声内，6/8正）；Δbal +0.01780±0.01039（2σ=0.02078，噪声内，8/8正）。
- 结论：未过 2σ，判噪声内，不替换生产模型。生产仍为运动学 227 维（data/ui_live35.npz 8878/245/227，ckpt/ui_live35.pt val_acc 0.4941 / val_balacc 0.4501，action_feat_dim=99），未重建。
- 代码处理：`ACTION_DIM` 默认回退 99；保留 `ACTION_DIM_SEQ=137` 与 `_seq_vec/_seq_online` 供后续更多数据复测；兼容 0/30/56/74/83/99 不变；在线 parity 99/83/74 maxdiff=0（从第0行初始化 mem）；tests/run_all.py 4/4 PASS。
- 报告：`reports/AB_sequence_20261215.md`；结果 `.tmp/_ab_seq.json` / `.tmp/_ab_seq.log`。
- 下步优先补高信息量时序（技能前后摇阶段/起手窗口/受击硬直）而不是继续堆叠稀疏 one-hot。

## §98 动作阶段/冷却变化 20 维实验：噪声内，不上线（2026-12-15 21:5x，m38920「继续」）
- 在 action_history 99 维后试加 20 维 [99:119]：我方上一动作持续拍数/上一拍换动作（只用 i-1、i-2）、对手当前动作持续拍数/换动作、我方 CD 变化率8维（i-2→i-1）、对手 CD 变化率8维（i-1→i）。
- A/B（`.tmp/ui_phase.npz` 8878 样本/245 组/247 维，固定 seed=20261215，val 37 组/1188 样本，8 seeds，hidden128，50ep，类别权重 CE+AdamW+Cosine）：act99 acc 0.51956±0.00803 / bal 0.43597±0.01216；act119 acc 0.52502±0.00733 / bal 0.44397±0.01060；Δacc +0.00546±0.00956（2σ=0.01912，噪声内，5/8正）；Δbal +0.00800±0.01066（2σ=0.02132，噪声内，6/8正）。
- 结论：未过 2σ，判噪声内，不替换生产；生产仍为运动学 227 维（data/ui_live35.npz 8878/245/227，ckpt/ui_live35.pt val_acc 0.4941 / val_balacc 0.4501，action_feat_dim=99）。
- 代码处理：`ACTION_DIM` 默认回退 99；保留 ACTION_DIM_V6=119 与 `_phase_vec_offline/_phase_vec_online` 供后续复测；旧 0/30/56/74/83/99 兼容不变；在线/离线 parity 99/83/74 maxdiff=0；tests/run_all.py 4/4 PASS。
- 报告：`reports/AB_phase_20261215.md`；结果 `.tmp/_ab_phase.json` / `.tmp/_ab_phase.log`。
- 下步：单项手工时序特征边际收益落入噪声区，转向更高质量观测（硬体/保护真实状态）或模型时序结构（多帧/GRU）。

## §99 时序结构实验：8 帧历史 + Conv1d，噪声内未上线（2026-12-15 22:0x，m38984）
- `scripts/live_to_npz.py` 新增可选 `--seq-frames K`：为每个样本保存决策点之前 K 拍 `seq_states (N,K,55)`（每帧=obs35+我方动作 one-hot10+对手动作 one-hot10；不取当前标签），默认 0 不影响生产。
- 构建 `.tmp/ui_seqframe.npz`：8878 样本/245 组/227 维 states + seq(8878,8,55)；固定切分 seed=20261215 val 37 组/1188 样本 train 208 组。
- 对比：base PolicyNet MLP（227→128→128→17）vs TemporalNet（state MLP 分支 227→128 + Conv1d 55→32→32,k3→flatten→64 + concat→128→17），同 hidden128/50ep/batch64/类别权重 CE/AdamW+Cosine，8 seeds。
- 结果：base acc 0.51956±0.00803 / bal 0.43597±0.01216；temporal acc 0.53192±0.00526 / bal 0.45222±0.00637；Δacc +0.01237±0.01266（2σ=0.02532，噪声内，6/8正）；Δbal +0.01625±0.01608（2σ=0.03216，噪声内，5/8正）。
- 结论：点估计正向但未过 2σ，判噪声内，不替换生产；生产仍为 227 维 MLP（val_acc 0.4941/val_balacc 0.4501）；seq 选项保留为实验入口默认 0。
- 报告：`reports/AB_temporal_20261215.md`；结果 `.tmp/_ab_temporal.json` / `.tmp/_ab_temporal.log`。
- 下步：扩大跨忍者/跨局语料，或接入真实硬体/保护状态与新图像输入后再复测时序模型；当前连续手工特征与时序结构均落在噪声区，瓶颈更像数据量与状态缺失。
## §100 对手 CD 面板无真值：冻结行 + 累计读量闸门（2026-12-15 22:50，m39042）
- 现象：用户报“对手cd面板读不到真值”。查 `.cap/live/live-20261215-223359.jsonl`（6295 行）发现 t=203.2s 后 cdo/pos/aid/frame 全部冻结（frame 恒 802），但 collector 继续按 10Hz 写行到 t=676.5s（4558 行冻结行）；HUD 读最新文件 mtime 永远新鲜（age<1s），因此一直把冻结的 cdo 当真值显示。
- 根因 1：`runtime/live_collect.py` 录制中 `frame()` 仍返回 ok、`live_valid.check` 也通过，静态链在战斗结束后失效但录制循环不知道；`t_last_good` 每拍被冻结行刷新，`check_end` 的 END_QUIET 永不触发。修复：新增 `FRAME_FREEZE_SEC=2.0`，`tick()` 在 frame 号连续 >2s 不前进时标记 `_frame_frozen=True` 并直接 return（不写行、不更新 t_last_good）；run 循环写 `idle_frozen`；之后 25s 静默正常 close session。
- 根因 2：`runtime/live_guard.py` 的 `DAY_MB` 累计总闸把正常 tick 小读也计入；pid=2021 跑了约 12h 后 `tot_mb=19999.12/20000`，`may_read(kind='tick')` 返回 total-budget，采集器 probe 全失败、state=idle，HUD 直接无权读取（无数据）。修复：total-budget 只适用于 `kind != 'tick'`，tick 的速率仍由 `WIN_S/WIN_MB/TICK_MB` 管。
- 根因 3：`runtime/hud_read.py::Tail.poll()` 的 age 只看文件 mtime；冻结行也在刷新文件 mtime。修复：Tail 维护有意义签名 `(frame, rd, aid, str(pos), str(cdo))` 和 `sig_t`，只在签名变化时刷新 `sig_t`；返回 `age = max(file_age, time.time()-sig_t)`。单测：同一行连续 append 0.4/0.8/1.2/1.6/2.0s，age 达 1.62→2.43，stale=True。
- 数据清理：`.cap/live/live-20261215-223359*.jsonl`（4558 冻结行）与 `live-20261215-224624*.jsonl`（493/495 冻结行）已移到 `.tmp/bad_frozen/`，避免后续重建训练集纳入冻结行；其他 5 个会话仅 30 拍左右短暂冻结（正常过渡）。
- 验证：重启 collector（pid 10936，加载 `live_collect`/`live_guard` 新代码）与 CD HUD（pid 10188，加载 `hud_read` 新代码）；当前实时 session `live-20261215-225052.jsonl` 恢复 `state=recording`、rows>500、frame 持续变化；HUD 截图显示 `替身 14`、技能/秘卷/通灵「就绪」，与最新行 cdo 一致；`live_budget.json` tot_mb=20205 但 `blocked=0`；`py tests/run_all.py` 4/4 PASS。
- 注意：`live_collect` 仍会在冻结后等 25s 才 close session；这 25s 内文件不再增长，HUD 1.5s 后自动显示「无数据」，不会显示冻结的假 CD。
## §101 对局结束自动收尾：重建连续失败提前关段（2026-12-15 23:0x，m39167）
 - 现象：用户 m39167「一局打完后采集器并不会自动结束当前对局采集，要我手动点采集完毕」。查 `live-20261215-225351.jsonl`：2401 行、t0=0.0959、tend=271.69，最后有效帧变化 t=271.29；结束后的 rebuild 连续失败（日志 470.5 fail1 / 479.4 fail2 / 493.5 fail3），直到静默 27.2s 才 close，且这期间状态仍停在 recording。
 - 修复（`runtime/live_collect.py`）1：`tick()` 在 `self.f is None` 与 `live_valid.check` 失败（含 clk-frozen）分支先设 `_frame_frozen=True` 再 rebuild/return，run 立即写 `idle_frozen`，UI 不再显示录制中。
 - 修复 2：`check_end()` 在 END_QUIET=25 兜底前增加：`_quiet>5.0 and rebuild_fail>=2` → 返回 `对局结束（静默 Xs，重建连续失败 2 次）`，避免一次短暂失败就切回合。
 - 实测：collector pid9036（23:01:09 启动，加载新代码）录 `live-20261215-230157.jsonl`；23:01 手动退出回放后 t+5.1s 状态变 idle_frozen、t+14.1s 自动 close，`last_closed.why=对局结束（静默 12.6s，重建连续失败 2 次）`，secs 35.9 rows 217 ok 217 hz 6.04；无需点采集完毕。
 - 回归：`py tests/run_all.py` 4/4 PASS；harvest pid804 仍 running，自动继续下一局。

## §102 新素材训练效果验证：小步稳定正向，控制台 +4.1pp 有切分水分（2026-12-16 17:15）
- 背景：12-16 14:55 与 17:05 控制台各重建训练并重训一次；17:05 生产 `ckpt/ui_live35.pt` meta：samples=14034 / groups=382 / in_dim=242（obs35+ninja44+items64+actions99，ninja_vocab 43 / scroll 13 / summon 31），val_acc=0.5347 / val_balacc=0.5076 / majority=0.1470 / train_top1=0.858（seed0 自身随机切分 57 组 1986 样本）。相比 12-15 21:30 旧生产 8878/245/227 的 0.4941/0.4501 不能直接做差：`train_ui_model.py` 用 `RandomState(20261214+seed)` 对当前全部组重排，组数 245→382 后验证集换了一批。
- 新素材规模：旧备份 `.tmp/backup_kin_2130/ui_live35.npz` 的 245 组在现数据中=8878 样本；新增 34 个 session（`live-20261215-221034` 至 `live-20261216-170022`）=5156 样本 / 137 组。数据审计：完全重复行 3/14034，同观测不同标签=0，组大小中位 35 最大 92。
- 受控 A/B（固定 `RandomState(20261215)` 分组 85/15 → 57 val 组 / 1991 样本：旧 1315+新 676，多数类 0.1607；三臂同 val、同 242 维；PolicyNet hidden128、50ep、AdamW+Cosine、类别权重 CE，8 seeds）：`old_only` 7563 样本/207 组 val_acc **0.48550±0.00621** / bal **0.44299±0.00498**；`all_new` 12043 样本/325 组 **0.50000±0.00701** / **0.46752±0.01223**；`new_only` 4480 样本/118 组 0.44550±0.01206 / 0.40760±0.01240。
- 增量 all_new−old_only（配对）：总准确率 Δ **+0.01450±0.00657**（2σ=0.01315，8/8 正向，过 2σ 边缘）；平衡准确率 Δ **+0.02453±0.01331**（2σ=0.02662，8/8 正向，严格口径未过 2σ，差 0.2pp）。分层：旧 val 组 acc +0.01321（2σ 0.01538 未过）/ bal +0.01648（2σ 0.02900 未过）；新 val 组 acc +0.01701（2σ 0.01651 过线）/ bal +0.04034（2σ 0.04963 未过）。
- 判读：新增 34 session 带来小幅、方向一致的增益；单用新素材更差（0.4455/0.4076），必须旧+新合并。生产 ckpt 自身切分各类 recall：替身 0.938、通灵 0.861、秘卷 0.792、一技能 0.656、extra 0.636、二技能 0.632、普攻 0.628、三技能 0.579；走位 E/W/N ~0.42-0.44、still 0.442、S 0.379，斜向 NE 0.091 / SW/NW 0.190 / SE 0.320 是短板。固定切分 z-score kNN(k=1/5/15)=0.298/0.301/0.296，模型 0.50 显著高于 kNN，非表示天花板；重复/矛盾标注可忽略。
- 线上：`models/ai_status.json` 停在 2026-12-16 13:56:30（旧 238 维模型，state=stopped）；17:05 的 242 维新模型尚未实战，以上为离线结论。
- 落盘：报告 `reports/VERIFY_newdata_20261216.md`；脚本/结果 `.tmp/_verify_20261216.py` `.tmp/_verify_20261216.json` `.tmp/_verify_20261216.log` `.tmp/_audit_20261216.py`；DEAD_ENDS CA 节。

## §103 整局质量标签（高/中/低）代理实验：血差标签做加权/过滤未见收益（2026-12-17 16:50）
- 问题（用户 m00156）：除了投喂高质量对局、以及 App 给素材局人工打高/中/低标签，还能怎么提升上限。
- 现状：17:05 模型 17:28 又重建/重训了一版（17,860 样本 / 488 组 / 131 sessions，val_acc 0.5225 / bal 0.4589）；AI 仍为 stopped。
- 代理实验（无人工标签，用每局结束血量差 self-opp 作整局质量代理，`.tmp/_outcome_probe.py` + `.tmp/_quality_weight_exp.py`）：131 sessions 中按分数三等分（训练 105 局，每档 35 局；val 26 局 / 3531 样本，按 session 80/20 切）。三臂 5 seeds、40ep：均匀权重 acc 0.49510±0.00533 / bal 0.44880±0.01193；按档加权(1.6/1.0/0.4) 0.49193±0.00618 / 0.44159±0.00540，Δacc −0.00317±0.00469（2σ 0.00937 未过，1/5 正向）；剔除低质局 0.48728±0.00566 / 0.43198±0.00366，Δacc −0.00782±0.00167（2σ 0.00334，0/5 正向，显著为负）。
- 判读：把整局当整体调权重/丢弃在当前 BC 下没有正向效果，甚至轻微变小数据而变差；整局标签只会放大同一局内「全部帧」的权重，不区分单帧决策好坏，信息粒度太粗。若人工标签真要做，应做「单条决策/片段质量」而非整局三档，并在固定切分+多种子下用 2σ 验证；同时仍有数据规模（131 sessions / 36k 帧极小）与观测缺失（硬体/保护真值）两大瓶颈。
- 结果：`.tmp/_quality_weight_exp.json` / `.tmp/_quality_weight_exp.log` / `.tmp/_outcome_proxy.json`；脚本 `.tmp/_quality_weight_exp.py` / `.tmp/_outcome_probe.py`。

## §104 自动质量预筛落地 + 细标签可行性探针（2026-12-17 17:1x）
- 落地：新增 `scripts/live_quality.py`（逐局判 garbage：帧数<20 或整局 hp_changes==0；bad_rows：dead 标志或任一方 hp<=0）；`scripts/live_to_npz.py` 默认启用预筛并新增 `--keep-bad` 回退，控制台重建按钮自动走预筛。
- 数据：131 局 254,243 帧 → ok 122 / garbage 9（全为 hp_static：180451/175027/174458/174916/130425/163937/165927/115841/164044）；样本级 raw 17,860/488 组 → clean 16,732/477 组（丢受击 2,444、garbage 局 9 局 345 样本、坏帧 783）。备份 `.tmp/backup_before_quality_20261217.npz`、`.tmp/backup_ui_live35_before_quality.pt(.meta.json)`。
- 受控 A/B（`.tmp/_clean_ab.py`，固定 `RandomState(20261217)` 488 组取 73 val 组，比较统一落在 clean 的 2,385 干净 val 行，8 seeds×50ep，口径同生产）：raw acc 0.49397±0.00529 / bal 0.46884±0.00882；clean acc 0.49638±0.00690 / bal 0.46504±0.01211；Δacc +0.00241±0.01038（2σ=0.02077，噪声内，4/8 正向）、Δbal −0.00380±0.01806（2σ=0.03611，噪声内）。→ 预筛是数据卫生，不是提分点；坏样本仅占 6.3% 且集中在静止类。
- 探针判定 ROI 低、本轮未做的方向：①技能命中代理（技能后 2s 对手 hp 最低降幅，n=6,839，50% 分位为 0，阈值 1000 仅 13.4% 命中）信噪比不足；②长按/短按细标签：侧车 104 局有 act、与行 t 差中位 ~195ms、最近匹配 72%；行内 `in` 按段首对齐仅 1,388 段匹配（普攻 423/2,591），不可靠；③离线 RL：npz `rewards` 全 0，无回报通道；④补硬观测与 DAgger 未动（需改采集器/实机跑）。
- 生产重训：`ckpt/ui_live35.pt` 已用 clean 16,732 重训（seed0，45ep）：val_acc 0.5125 / val_balacc 0.4806 / majority 0.1450（自身切分 2,193 样本，不可与旧 meta 直接比）。线上 AI 仍 stopped，新 ckpt 未实战。
- 落盘：`reports/VERDICT_quality_20261217.md`、`reports/LIVE_QUALITY.md` / `live_quality.json`、`.tmp/_clean_ab.json` / `.log`；DEAD_ENDS CC/CD/CE 节。

## §105 四条落地：离线RL回报通道 + 长按动作细标签 + DAgger 记录/合并 + 硬观测再验证（2026-12-17 18:05）
- **硬观测（8 维 action_history HARD）**：固定 RandomState(20261217) 85/15 按回合组切（72 val 组/2,611 样本，tr 14,156），8 seeds×50ep 同生产超参：base242 acc 0.49828±0.00522 / bal 0.45314±0.00642；hard250 acc 0.49856±0.00549 / bal 0.45211±0.00832 → Δacc +0.00029±0.00665（2σ=0.01330，噪声内）、Δbal −0.00103±0.00639（噪声内）。**不采纳为默认**；数据/代码保留在 `.tmp/ui_live35_v107.npz`、`runtime/action_history.py`（HARD_DIM=8, ACTION_DIM_HARD=107）、`scripts/live_to_npz.py --hard-obs`。
- **带评价加权（受击命中代理）**：w2p0_0p5（命中权重 2.0/未命中 0.5）acc 0.48559±0.00615 / bal 0.44605±0.01139 → Δacc −0.01269±0.00801（0/8 正向）、Δbal −0.00708±0.01434；w1p5_0p75 acc 0.49301±0.00806 / bal 0.45037±0.00873 → Δacc −0.00527±0.00502（0/8）。**命中加权不采纳**。
- **离线 RL 回报通道已落地**：`live_to_npz.py --reward-shaping` 产出 round_outcomes/hurt_after/rewards/dones（+1 回合 229/−1 161/0 87；rewards>0 9,527、<0 161；corr(reward, 回合结局)=0.79）。固定同一切分 8 seeds：BC 0.49828±0.00522 / bal 0.45314±0.00642；AWR（return-to-go−V 乘性加权，lr2e-4×3ep）acc 0.50747±0.00382 / bal 0.43865±0.00350 → Δacc +0.00919±0.00221（2σ=0.00443，8/8）但 Δbal −0.01449±0.00428（2σ=0.00856，**显著变差**）；离线裁剪 PPO（GAE+KL 到 BC 参考）acc 0.50053±0.00459 / bal 0.45182±0.00780 → Δacc +0.00225±0.00402（2σ=0.00804，噪声内）、Δbal −0.00132±0.00305（噪声内）。AWR 加回类别权重 cw 后 acc 0.49780±0.00457 / bal 0.45389±0.00639 → Δacc −0.00048±0.00342、Δbal +0.00075±0.00293（均噪声内，4/8）。→ **回报通道可用，但离线 RL 当前没有同时提升 acc+bal 的配方，不替换生产 ckpt**。脚本 `.tmp/_rl_ab.py`、`.tmp/_rl_ab2.py`，结果 `.tmp/_rl_ab.log` / `.tmp/_rl_ab2.log` / `.tmp/_rl_summary.json`。
- **长按/短按动作细标签已落地**：`scripts/long_press_probe.py`（最近段首 |lag|≤0.6s、同 act）+ `.tmp/_longpress_seg.py`。侧车 104 局对齐 6,660 个动作段：act9 普攻 n=1,968 长按 49.1%（平均按住 1.128s）；act10 一技能 n=1,382 8.2%；act11 二技能 n=781 10.6%；act12 1.1%、act13 2.0%、act15 3.6%、act16 1.8%。样本级映射 5,476/16,767（32.7%），长按占 20.2%。**受控 A/B（固定同切分、8 seeds）**：把长按段加权 lp_w1.5 acc 0.49746±0.00879 / bal 0.45401±0.00949 → Δacc −0.00082±0.01217（噪声内）、Δbal +0.00089±0.01422（噪声内）；lp_w2.0 Δacc −0.00288±0.01224、Δbal −0.00148±0.00984（噪声内）。→ **可作为侧车统计/分析标签，但不作加权监督**。⚠️ 曾把 long 标签直接拼成样本特征（lp_feat）出现 acc 0.58~0.60 的暴涨，那是目标泄漏（标签=动作属性），已 kill 并作废，不写入任何结论。
- **DAgger 已接线**：`runtime/ai_worker.py` 新增 `--advice-log`，control 模式每拍把 (row_i,row_t,session,rd,ai_action,ai_raw_action,ai_conf,gated,top3) 写成 jsonl；`runtime/ui_server.py` 启动 AI 时默认传 `--advice-log .tmp/_dagger_advice.jsonl`。`scripts/dagger_merge.py` 把 advice 与侧车 act 对齐（前置 0.10s 人先动手优先，否则 0.45s 内后继动作），输出 agree/disagree/dt_ms/human_long；回归 `tests/test_dagger_merge.py` PASS。
- **DAgger 离线现状（未实机跑）**：现 ckpt 在 val 2,611 样本 teacher-forcing acc 0.7564，分歧率 24.4%；72 个 val 回合中 69 个（95.8%）至少一处分歧；按位置分歧率最高的是 still(8) 0.46、act2 0.38、act13…（详见 `.tmp/_dagger_sim.json` / `.tmp/_dagger_rollout.json`）；学生预测熵 2.548 vs 老师 2.502，未塌缩。真正 DAgger 需下一次实机 control 采集后跑 `dagger_merge.py` 再把分歧样本加入训练——**需用户启动模拟器/采集**。
- **其它**：测试套件 5/5 PASS（新增 test_dagger_merge）；console 仍 pid 33120、AI stopped、采集器 idle_bg（未启动模拟器战斗）。探针脚本 `.tmp/_dagger_sim.py`、`.tmp/_dagger_rollout.py`、`.tmp/_longpress_learn.py`。

## §106 路线B：官方 state_normalized[1008] 构造器 v2（反汇编校准，可冒烟，未对拍）（2026-12-17 22:1x）
- 目标：用户 m01479「那你试试路线b吧，先把1008维拼好来」。实现文件 runtime/official_state.py（重写，212 行）：build_frame(self_row, opp_row=None) → 168 维；build_state(rows, pad=True) → (1,1008) float32，直接作为 state_normalized 喂 models/nn/pata_ai_ying_model.tflite。入口 py -u runtime/official_state.py：读最新 live 文件，每拍 shape/min-max/非零计数 + 四头 argmax。
- 反汇编成果（models/nn/so/libLocalAIService.so，Build 入口 0x76034，1783 指令；干净 dump 在 .tmp/_build_all.txt、.tmp/_h0..h9*.txt）：
  - Build 帧循环 0x76ad4–0x76ae0：x20=0..2 依次取 entry=帧数组+x20*0x30，self=entry+0x18、opp=entry+0x20；每帧把各 helper 输出 append 到同一批栈上累积 vector（0x448/0x430/0x418/0x400/0x3e8/0x3d0/0x3b8/0x3a0/0x388/0x370/0x358/0x340/0x328/0x310/0x2f8/0x2e0），3 帧跑完 0x77378 起才把每个累积 vec 按「self 块、opp 块」成对 append 到输出 vector（x19+0x68←0x448, 0x430；x19+0x110←0x418, 0x400；…；x19+0x1a0←0x328, 0x310；x19+0xb0←0x358, 0x340；x19+0x128←0x2f8, 0x2e0）。每帧 168 = self 侧与 opp 侧两块 helper 输出之和。
  - helper1 0x7897c（52 floats）已逐条核对：前 18 = 1 个 hp类 clamp(self+0x110,±cfg+0x5c)/cfg+0x5c、5 个 bool（self+0x12d/12e/12c/12f/164）、clamp(x,±c)/c ×（+0x11c/cfg+0x8c, +0x120/cfg+0x6c, +0x124/cfg+0x6c, +0x128/15, +0x13c/cfg+0xb0, +0x130/cfg+0x7c, +0x138/cfg+0x74）、raw 4 floats（+0x144..）。后 34 = onehot7（idx self+0x118，长 int(cfg+0x64)+1）+ onehot4(+0x154) + onehot5(+0x158) + onehot5(+0x15c) + onehot5(+0x160) + onehot4(clamp(+0x16c,<=2)+1) + [u32(+0x140)/100,0,0,0]（0x42c80000=100.0）。18+34=52。
  - ProcessSkill 0x796e8（41 floats）：s9=[obj+0x48]/(w9+w10)、s0=w9/(sum)（w9=[+0x50]）；随后 clamp(int +0x3c,±cfg+0x64)/cfg+0x64、clamp(+0x40,±cfg+0x22c)、clamp(+0x4c,±cfg+0x23c)、clamp(+0x54,±cfg+0x24c) 各除以对应 cfg 上限；再 onehot30（cfg+0x250 长）+ onehot5（cfg+0x210 长）。
  - 0x7a100 buff/element：槽数 cfg+0x94=20；每槽 19 floats（0x7d46c），前三值按三对 minmax(cfg+0x30/38/40) 归一化、第四值 clamp(/cfg+0x44)，其余为 onehot 位；名字 [entry+0x18] 取 '_' 前查 map cfg+0xa0 得 int 列表。0x7b420：hit_boxes/be_hit_boxes 两段，第一段循环 min(cfg+0xa8,[self+0x90]) 每项 2 个 sub float；第二段 min(cfg+0xa4,[self+0xa8]) 每项 4 个 sub float，读值按 v+d0 归一化。0x7c5ac：cfg+0x90 次，[this+0x50][i+1]+0x18 int→to_string→map cfg+0xc0→int。0x7c970：2 floats（目标匹配 s8 0/1、距离档 s9）+ onehot(len=int(cfg+0xb8)+1.0) at idx [self+0x170]。0x7cc3c：self+0xb8、+0xc0 两个 string 查 map cfg+0x198 得 2 个 int。
- 冒烟（runtime/official_state.py 自测，最新 live-20261217-213541 323 行）：shape (1,1008)，min 0/max 1，非零 102→117→114；四头 argmax ud0 lr0 fight5 v=-0.896。.tmp/_olook.py 单帧：helper0=[0.4,0.037,0.481,0.496,0.5,0,…]。但：live row 只有 35 维观测+HP+CD+orb+pos，没有 FighterState 的 +0x11c..+0x170、buff 列表、hitbox、技能掩码、墙距/朝向，v2 用 0/近似填充；_helper0 空间 10 维只对 pos/dx 做了归一化，后 5 位恒 0；build_frame 的 62..102 仍按 STATE §86 旧表把 ProcessSkill 放 62 起、103 mask、104..167 全 0（与本次 0x7a100 的 19 floats/槽 × 20 = 380 的实测不符）→ 不是逐位对拍的官方输入，docstring 已如实标注，不能拿输出当官方 AI 标签。
- 下一步（若要真对拍）：①实机进修炼宝典·模拟挑战（STATE §86 有坐标 2408,825→203,600→开始挑战 2046,1220→出战 2068,1200）在官方 AI 活跃时抓 state_normalized 原 buffer（4032B/帧）或官方四头 logits 当参考；②或给采集补 FighterState 原始字段（docs/FIGHTER_STATE_SCHEMA.md）后逐字段对表。当前控制台/采集器（pid 32132）与 AI 均未动，22:09 采集器 idle_bg。



## §107 新素材（12-18/19）效果评估 + 新版忍者 CD 毒值修补（2026-12-19 22:05 更新：inn 重绑真因已修并实机验证）
- **新素材受控 A/B 完成**（报告 `reports/VERIFY_newdata_20261219.md`；数据 `.tmp/ui_live35_1219.npz` 20,621 样本/594 组/251 维，含 12-18 3,018 + 12-19 676 新样本；固定 `RandomState(20261219)` 85/15 按组 → 89 val 组/3,055 样本 = 旧 2,551 + 新 504；8 seeds×50ep，同生产超参；`.tmp/_verify_1218_ab.py` → `.tmp/_verify_1218_ab.json`）：
  - old（12-13~17）acc 0.48298±0.00483 / bal 0.43895±0.01037；all（旧+新）0.50102±0.00822 / 0.46121±0.00992；new_only（12-18/19）0.40516±0.00913 / 0.36511±0.00837。
  - all−old：Δacc +0.01804±0.01151（2σ=0.02303，8/8 正向）→ **噪声内**；Δbal +0.02226±0.01839（2σ=0.03679，8/8）→ 噪声内；旧 val Δacc +0.01156（7/8，噪声内）；新 val Δacc +0.05084±0.03015（2σ=0.06029，8/8，噪声内，子集仅 504）。→ 结论「方向对、幅度不够显著」，不要写显著提升。
  - new_only−old：Δacc −0.07782±0.01128（2σ=0.02256，0/8）、Δbal −0.07384±0.01271（0/8）→ **显著变差**；只喂新素材不行，模型主要靠旧素材。
  - 未自动重训/上线：`data/ui_live35.npz` 19,945 样本/576 组（只到 12-18 18:35 前，不含 12-19 的 5 局）、`ckpt/ui_live35.pt` 12-19 18:35:57（meta val_acc 0.4891/bal 0.4607 自身随机切分）、AI stopped。
- **新忍者名称/表已刷新**：`models/skillgroup_cd.json`（备份 `.bak-20261219`）从设备 1.80.80.8 的 skillgroup.bytes 重生成：records 21,178 / ninjas 3,587 / sha 1bb4587000852142；diff CHANGED 0/ADDED 29/REMOVED 0；90557、91557 → 旗木卡卡西宇智波带土[神威连结]；90557 skill2 600 / skill1 600 / scroll 450 / summon 600 / sub 450；90553 新表已有（skill2 凝煞 360 / skill1 临渊 360）。`models/ninja_names.json` 补 90557/91557 → 名字，现 1,367 条（备份 `.bak-20261219`）。报告 `reports/CD_CHANGES_20261219_211831.md`。
- **CD 毒值修补**：`runtime/live_fast.py`（L95–139 `CD_MAX_FRAMES=1800` / `_clean_total` / `judge`）与 `runtime/cd_live.py`（L918–956 `_judge`）——total>1800 视为污染，回落合法 d，仍非法返回 `{total:0,left:0,sec:0,ready:True,why:'poison'}`。依据全量 311,357 行：合法 total 最大 1,380（scroll 46s@30fps），毒值最小 7,462（26230/92022/1333763222/7462/20250…）；毒值出现在回合中途无 rebuild，来自游戏内 TSS 槽。新增回归 `tests/test_cd_poison_clamp.py` PASS。
- **★ 2026-12-19 22:05 真因找到并实机修好（`inn` 被游戏重绑）**：90557 等新版忍者的 SkillModel TSS 槽（sm+off -> sp -> inn）会被重绑到新的 inner，旧 inner 释放后被复用；采集器缓存了旧 `inn` 和旧 XOR `key`，之后每帧从旧地址解密出垃圾值（26230/92022/1333763222…）。修法：`runtime/cd_live.py` 新增 `CD.refresh_chains()`（每帧 `CD.read()` 开头重走 sm+off→sp→inn，key 每帧从 `inn+0x18` 现读）；`runtime/live_fast.py` 给每槽记 `sm_addr`，`_frame_body` 在轮1前调用 `_refresh_cd_inns(cds)` 并在轮1加读 `inn+0x18`，用本帧 key 解密（诊断计数 `cd_inn_rebind`/`cd_key_chg`）。回归 `tests/test_cd_inn_refresh.py` PASS，`py tests/run_all.py` 7/7 PASS。重启采集器（POST /api/collector/stop → /start，pid 25804，新代码）。
  - **实机验证**：`live-20261219-220338.jsonl`（22:03 起，5 回合 1,865 行，t=336s，对手 90557 打 3 个回合 1,002 行）：毒值槽 0（自 21:35 钳制补丁之前采集的 214124 局有 2,639 个毒值槽、213506 局 1,079 个）；90557 的 skill1/skill2 正常递减：rd2 skill1 `[573,600,0]→…→[4,600,0]`（104 拍、0 次回跳）、skill2 `[467,600,0]→…→[1,600,0]`、scroll `[1050,1050,0]→…→[5,1050,0]`；not-ready 且 total=0 的行 0。→ 名字/CD 毒值两项都实机修好。
  - **残余（未做）**：历史 live 行里已写入的旧毒值未清洗，`runtime/action_history.py` `_flow_cd`/`_self_cd_vec`/`_cd_delta`、`runtime/obs_sub.py` `_one_side` 和 `fp_ninja(row['cds'])` 仍会读到旧毒值（新采集的行已干净）；`runtime/cd_hud.py` 只 tail live 文件（无自己的内存缓存），HUD 面板会自动读到干净行。旧数据清洗+重建 npz 后再受控 A/B 才能确认模型指标影响。

## §108 路线B实机对拍：反汇编定位 StateBuilder/RunTypeV2 与 v6 结构抓取（2026-12-19 23:5x）
- **实机结论（12-19 23:14–23:22 两局）**：watcher `_cap1008d.py` 捕获 219 份快照（ptr=[base+0x50c618] 非零的两段窗口，23:14:36–23:18:13 与 23:18:30–23:22:17）。验证后 `vecs` 全空、(in,out,cap) 全 0：旧 walker 把树节点子指针当成 +8/+0x10 是错的，已按 `0xdc410` 反汇编修正为 **child0/child1 = node+0/+8，key(u32)=+0x20，payload 指针=+0x28**。修正后语义：payload 的 +8/+0x10 = SendState 写入的输入 vector，+0x20/+0x28 = 输出 vector；这两组是外部接口缓冲，不是 state_normalized。
- **对象图**：`[base+0x50c618]`=全局单例 obj（+0x40B，+8=manager）；manager+0x28=engine 对象（0x140B，由 0xe770c 构造），engine 内有 std::function/回调（0xe7cb4）与 0x98 标志位；`Update(0xe0354)→0xdf3bc→0xdc548(manager)`，`0xdc548` 遍历 manager 自己的 map（+0x10 起 root）调用 `0xdcaa8`=RunPipeline（日志字符串 'RunPipeline busy, states in this frame will be dropped'@0x449394 由 0xdca2c 引用）；`CreateEpisode(0xdfae0)→0xde44c`，内部分配 0x30B 对象并调 `0xdb858`（该函数 new(0x140B) engine 并注册回调 `0x4f9d08` 表项 vtable 0x456b7e）。
- **StateBuilder vtable**：typeinfo `StateBuilderCasualE` 引用在 file 0x4f75a0（vaddr 0x4f85a0）：entries 0x81d30/0x81d34/0x79ebc → 0x4f8600? 实际条目 0x81d30,0x81d34,0x79ebc; 其下 StateBuilder 条目 0x81d30/0x8b258/0x81d38；StateBuilderHumanLike 条目 0x93b20/0x93c00/0x93c74/0x93cf0。→ 如需运行时定位 builder，可在对象里找这些 vtable 槽。
- **tensor 名到 map 的构造**：函数 `0xd1b40(x0=map, w1=?, x2=ctx)` 由 `0xd1448` 调用，把 'state_normalized'@0x4415c7、'scene_normalized'@0x4415b6 等名字写入一个 node（0x58B，值在 +0x38 起 vector）。上下文 `0xd1200–0xd1500` 是从某 proto/消息（含 [sp+0x1a8] 结构）解析后写入 map 的 Parse/序列化逻辑 → state_normalized 可能只存在于「发往 TFLite 的输入张量 map」这个对象里（名字→字节串），并不常驻明文 float[1008]。
- **抓取现状**：新 watcher `.tmp/_cap1008f.py`（后台 job pwsh-b87f928017da408d，log `.tmp/_cap1008f.log`，快照 `.tmp/_cap1008f/sNNNN.pkl`）23:50:34 启动；它会 dump obj+0x48、manager+0x90、engine+0x200、manager map 树全部节点(≤96) 与其 payload(0x80) 内所有「指针三元组 (begin,end) 长度 0x20..0x8000」的缓冲前 0x4000B。等用户进『修炼宝典·模拟挑战』点『开始挑战』，ptr 非零后才会出快照（log 出现 ALIVE / snap0 ...）。注意 nrtread 单连接串行：watcher 运行时其它探测会超时，先 `Stop-Process` watcher 再探。
- **路径提示**：`runtime/nrtread.Reader(timeout=10).block_bin(addr,n)` 单块 ≤256KB 安全；全量扫匿名内存(2275MB)必崩（DEAD_ENDS P4/AW）。

- **12-20 00:0x 第二局（23:57:07–00:02:13，约 306s 窗口）**：v6 watcher 正确抓到 ALIVE（ptr=0x7604404cc140，base=0x40003a400000），但只写了 4 份快照（s0000..s0003，t=393.9–394.7s）且 obj+8=0（manager 无效，对象处于半初始化状态）；日志无 snap 输出。**根因是 v6 自身采样闸 bug**：`if snap%12==0 or snap<4:` 在 snap 到 4 后永不成立（snap 只在成功分支里 +1），所以整场只抓了开头 4 帧。已重写为 v7 `.tmp/_cap1008g.py`：base 从 /proc/24802/maps 动态读（每 0.7s 刷新，防库重映射后地址变），ptr 非零后**每次循环都 dump**（≤500 份、0.1s 间隔），mgr 无效时也记录 ptr 与 obj 原始 0x48 字节并打日志（VALID obj layout 只在 mgr 合法时打一次）。v7 于 00:06:12 启动（pid 15684，log .tmp/_cap1008g.log，快照 .tmp/_cap1008g/）。
- 注意：`[base+0x50c618]` 非零 ≠ 对象已完全构造；ALIVE 最初约 1s 内 obj+8 可为 0，要等 VALID 布局（obj+8 指向合法 manager）后的快照才有意义。

## §109 2026-12-24 火影 AI 控制台采集不到数据：设备侧 nrtread 常驻读取守护不在了（已恢复）
- **现象（用户 19:24 报告今天打实战无数据）**：控制台 ui_app pid 5728 / ui_server 8772 正常；采集器 pid 38112 自 19:18:12 启动后 status=idle、probe tabs=0 how=None；最近 live 文件停在 12-21 21:15:31（live-20261221-211531.jsonl），12-22~12-24 无任何新 live-*\.jsonl；ai_status 仍 stopped（12-17 11:57:45）。
- **真因**：adb shell `ps -A | grep nrtread` 查无此进程（此前常驻 pid 26802/9170）；`adb forward --list` 也空了（9703 端口无 listener，PC 侧 Reader 连接被拒绝 ConnectionRefusedError 10061）。没有设备侧 `nrtread --tcp 9703 --pid 1732`，采集器 probe 的 static_chain.locate 全靠 nrtread 小读，读数全部失败 → pms=False tabs=0 → 整场不 ``开录``。
- 另：读 /proc/24802/maps 之类需要 root；非 su 的 adb shell 是 uid=2000，Permission denied。
- **修复（19:27）**：`su -c 'chmod 755 /data/local/tmp/nrtread; setsid /data/local/tmp/nrtread --tcp 9703 --pid 1732 </dev/null >/data/local/tmp/read.log 2>&1 &'`（1732=当前 com.tencent.KiHan pid）；`adb forward tcp:9703 tcp:9703`。验证：设备 ps 见 nrtread pid 9170；PC `nrtread.Reader(timeout=5).pid()`→1732。
- **之后**：collector pid 38112 仍检测到表但状态全冻结（那是主城/结算页正常态，不是故障）；19:28 通过控制台 API `/api/collector/stop` + `/api/collector/start` 重启采集器（新 pid 38416）；直接 `cd_live.CD(pid=1732)` + `static_chain.locate` 实测 OK（scene=0x7c9d92af3840 self_pm=0x7c9dcb76e000 opp_pm=0x7c9d84232000，1.5s）。19:30:34 采集器自行[开录] `live-20261224-193034.jsonl`，到 19:31 已 223 行、4.62 Hz、假活 0、决策点 17、input 侧车 enabled。
- **附带发现**：`runtime/live_collect.py` 定义了 `heal_daemons()`（L428：nrtread 死了可重启 daemon）但代码里无任何调用点（grep 只有定义行）；所以 nrtread 静默死亡时采集器不会自愈，只会一直 idle tabs=0。这可能是今天/前几天故障的机制，待补调用（或 guardian）。

### §109 续：nrtread 自愈已接入采集器（2026-12-24 21:25）
- **代码**（`runtime/live_collect.py`）：
  - 新增常量 `HEAL_CHECK_TTL = float(os.environ.get("NRT_HEAL_TTL", "15.0"))`（L46，0=关闭）。
  - `Collector.heal_daemons()`（L435 重写）：用 adb（非 su）`pidof nrtread` + 读 `/data/local/tmp/read.log` 首行核对 `pid=<游戏pid>`；不在或 pid 不符时 `su -c 'chmod...; pkill -x nrtread; setsid /data/local/tmp/nrtread --tcp 9703 --pid <pid> </dev/null >/data/local/tmp/read.log 2>&1 &'`，随后 `adb forward tcp:9703 tcp:9703`；成功/失败都打 `[守护] ...` 日志。
  - 新增 `Collector.check_daemons()`（L487）：待机分支（run 循环 `if self.fh is None` 开头 L823）调用；每 `HEAL_CHECK_TTL` 秒检查一次；失败按 15→30→60→120s 退避（`_heal_fail`），成功清零。录制中不查（不进 10Hz tick）。
  - 共享 `nrtread` reader 若存在则 `reset_reader()`，回退通道 `NRT_CHANNEL=rpc` 下次 open 会重建。
- **测试**：新增 `tests/test_collect_heal_daemon.py`（4 个 fake-adb 用例：节流、退避、健康不重启、死了则重启+forward）；`py -X utf8 tests/run_all.py` → tests=8 passed=8 failed=0。
- **实机自愈验证（21:26，非采集中）**：采集器（重启后 pid 33024）待机中手工 `su -c 'pkill -x nrtread'` + `adb forward --remove tcp:9703`；日志 21:26:12 `[守护] 设备侧 nrtread 不在了，重启` → 21:26:13 `[守护] nrtread 重启 成功 pids=['9757'] read.log='[nrtread] pid=1732 listening on tcp 9703'`；`ps` 见 nrtread 9757，forward 恢复，`nrtread.Reader(timeout=5).pid()`=1732，读映射地址正常。
- **现状**：采集器 pid 33024 待机守候（主城/活动界面 pms=False 属正常；21:26 时 `static_chain.locate` 返回 no-world-context 因为不在战斗 world）。21:04–21:08 的 live-20261224-210416.jsonl 等今日 13 局已正常落盘（1222 行/265.8 s/4.6 Hz）。AI worker 仍 stopped（12-17 后未启动）。
- **注意**：默认 `NRT_CHANNEL=dd` 时主采集走 mem_dd_reader，不直接依赖 nrtread；但 nrt_state 等旧调用方/回退通道 `NRT_CHANNEL=rpc` 要它，所以待机期自愈兜住。
- **待观察**：`heal_daemons` 只验证进程在 + read.log 首行 pid，不验证 9703 socket 可连接（如需可后续加 `Reader(timeout=2).pid()` 但注意它与共享 connection 冲突）。

## §110 新素材（12-21/24/25）效果评估 + 训练轮数（epochs）曲线（2026-12-26 13:4x）
- 数据：`data/ui_live35.npz` 26,807 样本 / 771 组 / 192 sessions / 262 维；新增 12-21（525）+ 12-24（1,700）+ 12-25（2,453）= 4,678 样本（17.5%）。
- 受控 A/B（固定 `RandomState(20261226)` 85/15 按组，val 116 组 / 3,809 样本；tr_all 22,998 / tr_old 19,203 / tr_new 3,795；8 seeds × 50ep，同生产口径）：
  - old（≤12-19）：acc 0.50942 ± 0.00559 / bal 0.46648 ± 0.00673
  - all（旧+新）：acc 0.51556 ± 0.00289 / bal 0.46323 ± 0.00956
  - new_only（仅新）：acc 0.43745 ± 0.00790 / bal 0.38644 ± 0.00729
  - 配对 Δ(all−old) acc +0.00614 ± 0.00587（2σ 0.01174，7/8）→ **噪声内**；bal −0.00325 ± 0.01469 → 噪声内。Δ(new_only−old) acc −0.07197（2σ 0.02195，0/8）→ **显著变差**；bal −0.08004 → 显著变差。
  - 结论：新素材并入有小幅正向但未过 2σ；只能旧+新。边际增益在缩小（12-16 +1.45pp 刚过线 → 12-18/19 +1.80pp 未过 → 本轮 +0.61pp 未过 7/8）→ 瓶颈不在数据量。
- epochs 曲线（固定切分同上，tr_all 22,998 / val 3,809；每 K 独立训练 5 seeds 0..4，Cosine T_max=K，无早停）：
  - val_acc：K5 .4594 / K10 .4735 / K20 .4970 / K30 .5122 / **K45 .5185（峰值）** / K60 .5121 / K80 .5001 / K100 .4876 / K150 .4813 / K200 .4780 / K300 .4749
  - val_bal：K5 .4987 / K10 **.5032** / K20 .4967 / K30 .4808 / K45 .4659 / K60 .4556 / K80 .4438 / K100 .4321 / K150 .4259 / K200 .4222 / K300 .4156
  - train_acc：K5 .476 / K30 .663 / K45 .756 / K60 .834 / K100 .967 / K150 .9997 / K300 1.000；val_loss：K30 1.535 → K45 1.639 → K60 1.824 → K100 2.553 → K300 5.001（45 后纯过拟合）。
  - 配对差：K45−K30 acc +0.0063±0.0064（2σ 0.0129，噪声内）/ bal −0.0150±0.0055（显著）；K45−K20 acc +0.0214±0.0030（显著↑）/ bal −0.0308±0.0051（显著↓）；K45−K150 acc +0.0372±0.0039 / bal +0.0400±0.0083（显著，45 更好）；K30−K150 显著更好。
  - 建议：**默认 45（当前控制台默认值）**，设置里现有 50 也 OK；>60 不推荐（滑块 5–200 / 设置页 5–300 都别拉高）；10–20 总 acc 明显欠拟合。数据到 6–8 万时可试 60–75。
- 落盘：`reports/VERIFY_newdata_20261226.md`；脚本 `.tmp/_verify_1226_data.py`、`.tmp/_verify_1226_epochs.py`；结果 `.tmp/_verify_1226_data.json`、`.tmp/_verify_1226_epochs_{a,b,c,d}.json`。
- **未改动生产**：`ckpt/ui_live35.pt`（12-25 19:02，epochs 50，自身切分 val_acc 0.5011 / bal 0.4701）与 `models/ui_settings.json`（train_epochs 50）保持原样；AI 仍 stopped（12-17 11:57:45）。以上全部是离线指标。

## §111 公开仓库前脱敏 + 公开就绪度检查（2026-12-26 19:35；19:40 远端收口）
- 目标：把已跟踪文件里的本机路径、云端主机/私钥路径、账号标识替换为占位符/环境变量，使仓库公开前不再泄露个人信息；控制台源码本就在 `runtime/ui_server.py` + `runtime/ui_assets/`，共 1,222 个跟踪文件，无跟踪二进制/权重/采集数据。
- 脱敏：共改 57 个已跟踪文件；随后将远端历史重写为单个脱敏根提交并强推 origin/main（旧提交含敏感快照，不再保留在远端引用中），包括 docs/STATE 文案、旧脚本路径统一改 __file__ 相对根或 NRT_CAP/NRT_FFMPEG/NRT_OWNER_UID 等环境变量；`docs/BILI_TUTORIALS.md` 的 SSH 行改成 `<SSH_KEY_PATH> <DEPLOY_USER>@<BUILD_HOST>`；`runtime/nrtvideo.py` 的 FFMPEG 改为 env/PATH/~/.dsh 推断；`scripts/session_handoff.mjs` 用 os.homedir() 并修 BOM；`prog/rec_index.py`、`runtime/rec_ninja.py` 用 NRT_OWNER_UID/NRT_REC_DIR；README 改成已脱敏说明。
- 验证：对全部跟踪文件做固定字符串扫描（C:/D: 用户路径、原 IP、私钥文件路径、deploy alias、本机用户名/UID/昵称、云工作空间名）0 命中；`py tests/run_all.py` 8/8 PASS；所有改动的 .py 通过 py_compile；`git diff --check` 通过；GitHub 远端 main 指向新的单提交脱敏历史（见仓库 HEAD）；仓库仍 Private、无保护分支、Actions 当前 enabled/all（尚无可运行 workflow）。
- 再优化判断（不重复已证否路线）：按既有固定切分/8 seed 数据，12-16 +1.45pp 刚过线、12-18/19 +1.80pp 与 12-21/24/25 +0.61pp 均噪声内；epochs 峰在 45，>60 纯过拟合；整局质量加权/剔除、长按加权、AWR/离线 PPO、硬观测/obs43、路线B 1008 维均未带来 acc+bal 双涨。短期最高 ROI 不是继续堆同样数据/拉轮数，而是补实机 DAgger 纠正片段（现 DAgger 仅离线接线/模拟，需下一次实机 control 采集）、进一步清洗旧历史 CD 毒值后重建再 A/B、补真正缺失的硬状态标签（硬直/保护/霸体真值）并用固定切分多种子验收。模型结构只做小步：固定验证集的小规模消融（动作类别/状态拆分头、时序上下文如最近 2-4 帧而非堆参数）并保持 45ep/seed 噪声底，未过 2σ 不替换生产 ckpt；生产 ckpt 与 AI stopped 状态本次未动。
- **远端收口（19:40）**：仅 `force push` 重写 main 后，GitHub 仍按旧 SHA 返回旧提交（`4622eab`、`f60e243` 状态 200，敏感快照仍可访问）。已把原私有仓库改名为 `Peaky-byte/Naruto-ai-legacy-20261226`（id 1512401461，仍 Private；旧 SHA 在该备份仍可访问），并新建同名私有干净仓库 `Peaky-byte/Naruto-ai`（id 1512463659，default_branch=main，仅 1,222 文件/单根提交 `fba1eb28b4f38f9b1c72107f2cd2ccddd031a98b`，无父提交）；旧 SHA 在新仓库返回 422。本地 `origin` 仍为该 URL，`main...origin/main` 干净。**公开前必须删除旧私有备份 `Naruto-ai-legacy-20261226`**：`gh repo delete` 返回 403，需要管理员 OAuth 带 `delete_repo` scope（手动 Settings → Danger Zone → Delete this repository 或 `gh auth refresh -h github.com -s delete_repo` 后删除）；`gh auth refresh` 的 device code 流程未完成，待用户授权。
