# PROPOSAL_1116B — 下一轮实验：把「未受控变量」压到 1 个

作者 proposer（task-3） · 日期 2026-11-16 · 状态 提案（不改代码，不跑设备）
上位文档 docs/PLAN_NEXT_EXPERIMENTS.md · 判据基线 runtime/ab_protocol.py

核心判据线：项目五次在线 A/B 翻车，每次都是「报出来的数里混着一个没被控制的变量」（docs/BC_SCORE_FORENSICS.md:7225）。本提案唯一目标——让本轮 A/B 里只剩一个会变的量，不是增加模型结构。

---

## 0. 先说结论：正在跑的这一轮不构成 A/B 对照

实读 .cap/run_h51e_on.log（9506B / 149 行，末行 22:07:00）与 .cap/teach-1116-214329-h51e_on.jsonl（2929006B / 1773 行 / 20 局）。该批已跑完，下面七条硬事实全部基于全批（.tmp/plan_b2facts.py → .tmp/plan_b2facts.log），不是 5 局 peek：

| # | 事实 | 证据 |
|---|---|---|
| F1 | 没进接管模式，动作全由规则专家出 | .cap/run_h51e_on.log 全 149 行里没有「接管模式」行（只有 runtime/autoplay.py:4810 才打印）；jsonl 的 bc_src = {exp: 1773/1773} |
| F2 | 两臂其实是同一个策略 | 专家出招时 bc_arm=A(949 行) 与 B(824 行) 只差 ckpt 记录的 argmax 列；runtime/autoplay.py:4137 的接管分支没进 |
| F3 | ep0 的 hp 列是脏的；且「hp_side 缺口已补」只补到文件没补到生效 | log:18「侧别是反的，已交换并回写（△self 0.041286）」→ ep0 内换过一次语义；models/hp_side.json（22:44:30 版）的 how 已含交换字样，但 pid=2164 与实测 pid 2302 不等 → 整份被跳过（.cap/v_side_pid.log：[3] pid 相等? False、[6] hp_fast.verify_cache(pid=2302) -> None、[4] nrt_state.load() src=hp_field） |
| F4 | 开关集与历史对照批全不同 | h51e_on 独占四行：[atk] 平A 0.40s(:2) / [skill] 技能闸门 开(:3) / [lock] 动画锁拦截(:4) / [bands] [1.0,1.5](:11)；realcd3/4、altA、altB、eA、eB 六批**这四行全部 absent**（本次用真 regex 逐文件复核，PowerShell Select-String -Pattern '\[atk\]'） |
| F5 | **每局开场血条不是满的**：hp_o[0] ∈ [0.1484, 0.9320]，0/20 局 ≥0.98 | 20 局 hp_o[0] = 0.274/0.769/0.308/0.932/0.557/0.486/0.402/0.148/0.369/0.763/0.816/0.668/0.868/0.549/0.836/0.755/0.785/0.748/0.503/0.822；对照 realcd3 16/20 ≥0.98、realcd4 17/20、altB 19/24、eA 16/16、eB 31/32（.tmp/plan_carry.py / .tmp/plan_epgate.log） |
| F6 | 局内 hp_o 仍单调，回血只发生在**局与局之间** | 全批 hp_o 上跳 3 拍（ep8/14/18 各 1，最大 +0.01575 < HP_UP_EPS=0.02），>+0.02 的上跳 0 拍；而跨局抬升达 +0.34~0.9（.tmp/plan_hpup.py、.tmp/plan_epgate.log）→ 想用「回血」当变量，采样点根本不在局内 |
| F7 | 45% 的局被 hp_o 打到 0 提前结束，`--run 120` 太短 | 逐局行数 31/35/120/120/120/120/39/5/109/120/80/60/120/61/120/120/120/120/90/63（avg 88.7，仅 10/20 打满 120）；hp_o 末拍 ≤0.011 的 11 局；对照 realcd3 avg 320.5 行、realcd4 303.3 行（.tmp/plan_hpdetail.py、.tmp/plan_eplim.log） |

F1 是 PLAN 级缺口，不是 runner 手误：docs/PLAN_NEXT_EXPERIMENTS.md:135-137 给候选 A 的原命令本身没写 --bc-takeover，而 runtime/autoplay.py:4729 的开关是 store_true default=False、:703 BC_TAKEOVER=False。照抄 PLAN 必然跑出「并行记录」而不是「接管」。

F5+F6+F7 三条不是「数据质量问题」，是**判据单元被破坏**：

- F5 → 以「局」为单元的配对要求两臂初始条件同源，而 h51e_on 每局开局血量各异（0.148~0.932），且木桩血量在局间不回满（runtime/panel.py:121-127 的 summon_enemy() 只做 R.tap(*BTN_MOVE_ENEMY) 传送，不回血；runtime/autoplay.py:4551-4559 只在连续 12 拍 dist>5.0 时才调它）。**任何「逐局转化率」的跨臂比较在这批里都不能直接做**。
- F7 → `--run` 的 n 是**每局拍数上限**（runtime/autoplay.py:3535 签名 `def run(n=600, ...)`、:4862 传 a.run），提前结束来自 runtime/autoplay.py:4566-4568 的 `if term or trunc: print("  本局结束"); break`。120 拍下 45% 的局在打到 hp_o=0 时被截断，于是「出招次数」本身成了臂间差异——这又是 docs/BC_SCORE_FORENSICS.md:7225 说的那种没被控制的变量。
- 出招**密度**却同源：h51e_on 12.9 招/100 行、realcd3 9.1、realcd4 9.4、altA 12.5、altB 9.3、eA 11.8、eB 8.1（.tmp/plan_mix.log）→ 差的是「局有多长」和「出什么招」，不是「多久出一招」。所以修法是加长局 + 换单元，不是改采样率。

### 0.1 这批数据的正当用途：一份天然空对照

两臂策略相同 → A vs B 的逐局差异全部是噪声（RNG、时序、对手初始位、面板抖动）。这是本项目第一次拿到「同配置、同代码、同一天、同开关集、只差一个标签」的重复样本。
→ 用它估 σ，不用它判 Δ。这是对 PLAN §2.1 判据的第一处修正（详见 §4.2）。

实测这一份空对照（.tmp/plan_emptyctl.py → .tmp/plan_emptyctl.log，win 定义 + 逐招射程 + 末 36 拍 trim）：

| 臂 | 局 | 射程内出招 | 命中 | 转化率 |
|---|---|---|---|---|
| A | 10 | 55 | 24 | 43.6% |
| B | 10 | 37 | 13 | 35.1% |

Δ(A−B) = **8.50pt**，二项 se = 10.31pt，|Δ|/se = 0.82 → 与 0 完全相容。也就是说：**在 n_cast≈100 的量级上，这套判据只能分辨 >20pt 的效应**。这把「主判据阈值得先算功效」变成了硬约束（§2.2 设计表），不能让「Δ 不显著」被误读成「开关无效」。

另需注意：这 20 局里 7 局出招数为 0（ep0/1/6/7 全程没进射程，ep11/15/18 射程内只有 1~2 次）→ 真正贡献方差的只有 12 局左右，n_eff 远小于 20（§4.2 的 ICC 分解给出同一结论）。

---

## 1. 前置闸门 G0（任一不过就不许开跑）

| 编号 | 闸门 | 判据 | 出处 |
|---|---|---|---|
| G0-1 | hb_live 必须停 | 进程表无 hb_live；否则 nrtread 串行 accept 会饿死 autoplay 自己的读 | runtime/hb_live.py:1-54（serve/close 串行）；task-1 硬前置 |
| G0-2 | 命令必须含 --bc-takeover | 启动日志出现 [bc] 接管模式 那一行 | runtime/autoplay.py:4810；.cap/run_h51e_on.log 是反例 |
| G0-3 | 两臂 bc_src 采样 | 跑完立刻统计，两臂 bc 占比 ≥90% 且都不为 None | 反例 altA {None:8293}、h18fx0 {None:120}（.tmp/plan_audit2.py）——这两批被当 c70/c79 臂用了，其实专家在打 |
| G0-4 | hp 侧别干净 **且真的在生效** | 三件都要：① how 不含「交换」；② `py -u runtime/hp_sanity.py --verify-only` 打印 pid 与实测 pid 相等（models/hp_side.json 里的 pid 会被 nrt_state.load() 直接比对，不等则整份跳过）；③ 跑中不出现「侧别是反的」。任一不满足 → 该局及之前所有局整段作废 | runtime/hp_sanity.py:181 只在判反时写 how；runtime/hp_sanity.py:630 写 swapped_at；反例：22:44:30 版 hp_side.json pid=2164 vs 实测 2302（.cap/v_side_pid.log [3] False / [6] None） |
| G0-5 | 配置指纹可比（双证） | 两批的 [prep] 文字行 + **开关像素三元组**逐项相同：`开关 (629,290)`=SW_INF_FIRE / `(389,290)`=SW_ENEMY_ATK / `(1167,290)`=SW_NO_REGEN。像素行比 [prep] 更硬（[prep] 是代码自己打印的，像素是面板实况） | runtime/panel.py:29-32；h51e_on log:13-16 = 关/开/关；realcd3 log:7-10 = 关/关/开；eA log:10-13 = 关/开/关 |
| G0-6 | 日志行存在性 | [prep] 必须存在；缺 [atk]/[skill]/[lock]/[bands] 的批 = 旧代码批，不可与新版批对照 | .cap 下 realcd3/4、altA、altB、eA、eB 六批这四行**全部 absent**（真 regex 复核，见 F4） |
| G0-7 | 动作构成随判据一并报 | 每条臂报 aname 分布 | §4.7：扁平射程会把动作构成差异伪装成射程内出招数差异 |
| G0-8 | **每局开场血条必须是满的** | 逐局断言 hp_o[0] ≥ 0.98；不满足的局作废，且若 >20% 局不满足 → 整批作废重跑（说明面板复位失败或木桩没回到满血） | F5：h51e_on 0/20 达标（0.148~0.932）；对照 realcd3 16/20、eA 16/16（.tmp/plan_epgate.log） |
| G0-9 | **hp_s 指纹**（区分木桩场/受击场） | 报三项：hp_s<0.9 的拍占比 / hp_s=1 的拍占比 / hp_s min。木桩场应 ≈0%/100%/1.0；受击场应 >90%/<5%/<0.1。两种场**不许混在同一轮对照里** | 实测 h51e_on 15.2%/55.1%/0.2788（第三种场）；realcd3/4/altB 0.0%/100.0%；eA 94.6%/2.0%、eB 97.5%/0.4%（.tmp/plan_hps.log） |
| G0-10 | hp 侧别自检逐局记录 | 20/20 局判定正确、0 次「判不出」。有 1 次失败即该局作废（它意味着木桩可能没站在旁边，射程口径同时失效） | h51e_on 实测 17 正确 / 1 交换 / **2 失败**（log:30、:36「判不出：△self 0.000000 / △opp 0.000000」）（.tmp/plan_logsum.log） |
| G0-11 | 每局必须打满预算或明确截断原因 | 逐局行数 ≥0.9×n；hp_o 打到 0 提前结束的局占比 ≤5%；否则「出招次数」会变成臂间差异 | F7：h51e_on 10/20 打满，11/20 局 hp_o 末拍 ≤0.011；--run 400 下 realcd3 是 6/20 触顶（.tmp/plan_eplim.log） |

> G0-6 最容易被忽略：代码版本本身就是一个未受控变量。11-16 加闸门 print 之前的所有批，与之后不是同一个程序。
> G0-8~G0-11 是本轮复核新加的：它们全部来自「h51e_on 已经跑完的那 20 局」暴露出来的口径错误，不是理论担忧。四条的共同点是——**它们都能在开跑后 60 秒内用一条 python 断言判掉整批**，成本几乎为零，却正好是让前五次 A/B 翻车的那类变量。

---

## 2. 候选 A：真实 CD + 敌人攻击=开 → 决策树

### 2.1 正确定义（替换 PLAN §2.1 的命令）

A 臂必须同源同代码重跑，不能拿 11-13/11-14 的 realcd3/realcd4 当对照——那是跨代码版本、跨开关集、跨 hp 语义的跨批比较，配对单元根本不成立（§4.1）。核心改动：把「对照」从「历史批次」改成「同日同代码的另一批」。

| 臂 | 命令（两批只差一个 flag） | 局数 | 单局 | 预计 |
|---|---|---|---|---|
| A-on（敌人攻击=开） | py -u runtime/autoplay.py --run 400 --hz 10 --tag h52on --episodes 20 --real-cd --enemy-atk --skill-gate --atk-cd 0.40 --bc-takeover --bc-ckpt ckpt/_h13c70_s0.pt --bc-ckpt-alt ckpt/_h13c79_s0.pt > .cap/run_h52on.log 2> .cap/run_h52on.err | 20 | **400 拍** | **约 2.1h** |
| A-off（敌人攻击=关） | 同上，删掉 --enemy-atk，--tag h52off | 20 | 400 拍 | 约 2.1h |

单局为什么从 120 拍改 400 拍（这是 B2 修订的第 1 处，原来的 120 是错的）：

| 理由 | 证据 |
|---|---|
| 120 拍下 45% 的局在 hp_o=0 时被截断，局长不可比 | F7：逐局行数 31/35/120/120/120/120/39/5/109/120/80/60/120/61/120/120/120/120/90/63；hp_o 末拍 ≤0.011 的 11 局 |
| `--run` 的 n 是**每局**拍数上限，不是总拍数 | runtime/autoplay.py:3535 `def run(n=600, ...)`；:4862 `return run(a.run, ...)`；:3579 `env = E.NrtEnv(..., max_steps=10 ** 9)` |
| 历史对照批本来就是 400 拍 | realcd3/realcd4 均 `--run 400`（逐局上限 400、实际 avg 320.5/303.3 行，.tmp/plan_eplim.log）；altA/B、eA/eB 是 300 |
| 固定窗口单元（§2.2）需要局足够长才有完整窗口 | h51e_on 在 120 拍下只凑出 11 个完整 100 拍窗口；400 拍可凑 3~4 个/局（.tmp/plan_winunit.log） |

机时按**实测拍价**算，不用 0.1s/拍：h51e_on 的 wall = 61.3s 固定 + 0.792s/拍（--enemy-atk + --skill-gate + --atk-cd 0.40 让每次出招都要等动画），是历史批 0.13~0.20s/拍的 4~6 倍（.tmp/plan_wall2.log）。400 拍 × 20 局/臂 ≈ 2.1h，两臂 ≈ **4.2h**（.tmp/plan_power2.log）。

> 注意 A-off 臂的拍价会明显低于 A-on（无敌人攻击时没有受击动画），实测对照：--enemy-atk 关的 realcd3/4 是 0.200s/拍。所以两臂实际机时不同是**预期内的**，不是异常。

顺序：两批必须同一天、同一份代码、中间不改任何文件；跑完立刻把 git status --short 存进 .cap 作为代码冻结证据。

为什么不沿用 PLAN 的写法：PLAN §2.1 的「Δ(还手−不还手)」里「不还手」臂指向 realcd3+realcd4，但——realcd3/4 的 bc_src/bc_arm 列都没有（probe 实测 takeover=False，只有 bc_act）→ 连臂标签都没有，谈不上配对；它们缺 [atk]/[skill]/[lock] 行 → 代码版本不同（F4）；它们从没跑过 hp_sanity → hp 语义不同源。用它们做对照，按 docs/BC_SCORE_FORENSICS.md:7225 的定义，又加了一个没被控制的变量。

### 2.2 主判据 M（口径写死，不许换）

- 单元：**固定 100 拍窗口**（不是「局」）。局内按 t=0..99、100..199、200..299…切窗，每窗末 36 拍右删失剔除（因为 LAG_MAX_OF 最大 36，末段命中窗口被截断）；窗口内射程内出招 ≥1 才计入。这样一条 400 拍的局给 3~4 个单元，而不是 1 个。
    - 为什么不用「局」：局间方差占主导，ICC 实测 0.49~0.92（.tmp/plan_decomp.log：h51e_on 0.50 / realcd3 0.62 / realcd4 0.55 / eA 0.92 / eB 0.88），局内 1 个聚合值会把 400 拍的出招压成一个数，浪费 3/4 的样本。
    - 为什么不用「拍」：全批 84~99% 的相邻拍 hp 根本不变（.tmp/plan_hpflat.log：h51e_on 89.0% / realcd3 84.2% / eB 99.0%），拍级标签几乎是常数，没有区分度。
    - 右删失必须是 36：`_lagmax` 表里最大就是 summon 36（runtime/autoplay.py:3836-3918）。少了会人为压低转化率，多了会把下一窗的命中算进这一窗。
- 出招拍：action not in range(0,9)（与 runtime/ab_protocol.py:59 MOVE=set(range(0,9)) 一致）。
- 射程内：逐招查表，不用扁平 3.00。REACH_CAP = {attack 3.00, skill1 4.00, skill3 2.20, c1c2 1.50, c3a 3.00, c1La 2.00}，REACH_MIN = {skill3 0.90}，表外招式退回 3.00（runtime/autoplay.py:1150-1162、:1816-1817）。
- 命中：用 hp_o 下降，不用 hit 列。出招拍 t 起、到 _lagmax(aname) 拍内（LAG_MAX_OF：attack 34 / summon 36 / scroll 12，其余 24；runtime/autoplay.py:3836-3918），出现任意 hp_o[t+k] < hp_o[t] - HIT_EPS 即算命中，HIT_EPS = 0.0015（:103）。
    - 这是对 PLAN 的实质修正：PLAN 主判据引用 plan_convert.py 的 next 定义（只看下一拍）。同一批数据换定义，eA 从 4.3% 变 30.3%（.tmp/plan_convdef.py，win 定义），因为多数招落地 lag=2~4（realcd3 lag1 仅 15.4%、lag≥2 占 80.0%，.tmp/plan_attrlag.py）。
- 统计量：**逐窗**转化率（射程内出招中命中的比例，按窗内计数加权汇总到臂）；报中位与均值两个，主看均值（加权）；Δ = 均值(on) − 均值(off) 与 中位(on) − 中位(off) 各报一次，同号才算数。
- 阈值：Δ < −2σ 且 |Δ| > 2σ 才算显著；σ 见 §4.2。**并且必须报功效**——下表给出本设计能分辨的最小效应，Δ 若不显著要写明「小于本设计可分辨下限」而不是「无效应」：

| 每局拍数 B | 局数 N/臂 | 出招/局 | 可分辨 2σ（pt） | 单臂机时 | 两臂机时 |
|---|---|---|---|---|---|
| 120 | 20 | 6.6 | 16.3 | 0.87h | 1.74h |
| 200 | 20 | 11.1 | 14.4 | 1.22h | 2.44h |
| **400** | **20** | **22.1** | **12.8** | **2.10h** | **4.20h** |
| 400 | 30 | 22.1 | 10.4 | 3.15h | 6.30h |
| 400 | 40 | 22.1 | 9.0 | 4.20h | 8.40h |

（表来源 .tmp/plan_power2.py → .tmp/plan_power2.log：p=0.408、var_betw=0.03003、出招密度 0.0553/拍、拍价 0.792s、固定开销 61.3s，全部取 h51e_on 实测的**最坏情形**。若 A-off 臂真的更快，实际机时会低于此表。）

> 选 **400 拍 × 20 局**而不是 120×60：同样是约 2h/臂，400×20 能分辨 12.8pt、且每个局内还能切出 3~4 个窗口做 ICC 复核；120×60 只能分辨 9.4pt 但每个局只有 6.6 次出招、单局转化率会被 0/1 抖动主导（F5 的开局残血下尤其糟）。**先保证每局内部可比，再谈局数。**

### 2.3 辅助判据（三条，只做解释不做判定）

| 编号 | 内容 | 同源参照值 |
|---|---|---|
| A-aux1 | 「hp_o 下降总量 ÷ 出招拍数」，**按 §2.2 的逐窗口径**汇总（不是逐局），要求 on < off×0.5 | realcd3 3.24% / realcd4 3.11% / eA 0.26% / eB 0.23%（.tmp/plan_hitaudit.py） |
| A-aux2 | 受击拍占比（最近 2 拍 hp_s 掉过），按出招/总拍 | eA 30.3% / eB 30.6% / altA 0%（.tmp/plan_hitstun.py） |
| A-aux3 | move/still 累计位移比 k=6 | eA move 0.724 < still 0.860（.tmp/plan_cum.py） |

### 2.4 决策树

    G0 十一条全过？ --否--> 作废重跑（不许带病入判据）
            |
    A-on 20 局×400 拍 / A-off 20 局×400 拍（同日同代码，只差 --enemy-atk）
            |
    三关：bc_src>=90% 两臂 / 无 hp 交换局 / [prep][atk][skill][lock][bands] 行齐全
    三关后追加：G0-8 逐局 hp_o[0]>=0.98 / G0-9 hp_s 指纹一致 / G0-10 自检 0 失败 / G0-11 打满率>=95%
            |
    算 Δ（win 定义 + 逐招射程 + hp_o 下降）
            |
    +-------+---------------+
  Δ<-2σ      |Δ|<=2σ        Δ>+2σ
    |            |            |
  结局1        结局2        结局3
 归因结案      拆第三变量     查 H1
 转候选B      A2/A3 两格     否则收工

#### 结局 1 —— Δ 显著为负（on 臂明显更差）

判定：验收③（docs/BC_SCORE_FORENSICS.md:7549 的 N1~N4）崩塌归因锁定为「敌人攻击=开」这一个开关。候选 A 结案；本轮不转 B/C 的训练，先把归因写进 docs/BC_SCORE_FORENSICS.md 新章节。

下一步（两组，可并行，共用同一批数据）

1. 复核不是副作用：把 on 臂的 A/B 两臂分开各算一遍 Δ。两臂都负 → 是开关效应；只有一臂负 → 是 ckpt×开关交互，需再跑一次换 ckpt 顺序。

        py -u runtime/ab_protocol.py --patterns ".cap/*h52on*.jsonl" --a A --b B --json > .cap/ab_h52on.json

2. 转候选 B（准入见 §3.1）：既然「敌人攻击=开」下网络出招就崩，问题在标签分布（受击场采不到 move 语义），B 的 --move-fix 正好对症。这是 B 的唯一合法准入路径。

失败分支：on 臂内部 A/B 差异也 >2σ → ckpt 本身在受击场不稳定，只报「开关效应 + ckpt 不稳」两条，不进 B（B 会新增未受控变量：改标后的训练集与旧 ckpt 不可比）。

#### 结局 2 —— Δ 不显著（|Δ| ≤ 2σ）← 预期落这里（注意：本设计可分辨下限只能到 12.8pt，见 §2.2 设计表）

判定：敌人攻击开关不是主因，或 σ 大到测不出。

**这里必须纠正 PLAN §2.1 的失败分支**：PLAN 写「改跑 真实CD+不还手+禁止回复=关」，但本代码里「禁止回复」不是独立开关——runtime/autoplay.py:3572 是 `_P.set_switch(_P.SW_NO_REGEN, not bool(enemy_atk))`，**NO_REGEN 恒等于 not enemy_atk**；CLI 全量参数表（:4661-4754）里也没有 --no-regen，只有 --enemy-atk / --real-cd / --skill-gate / --atk-cd / --lock-still / --rhythm-gate / --combo-n / --hold-trim。

**→ 「敌人攻击」与「禁止回复」在本代码里是同一个开关的两个名字，完全共线，无法单独拆开。** 全部历史批次都满足这条恒等式：realcd3/4 = 敌人攻击关+禁止回复开、eA/eB = 敌人攻击开+禁止回复关、altA-C = 敌人攻击关+禁止回复开、h18fx = 敌人攻击开+禁止回复关、h51e_on = 敌人攻击开+禁止回复关（.tmp/plan_batchargs.py、.cap/run_h51e_on.log:16）。即 39836 行历史数据里「禁止回复」从没被独立变动过一次。

所以：

- **候选 A 的结论只能归因到「敌人攻击+回血」这个复合开关**，不能拆成两个变量写进结论；§6 摘要与后续 HANDOFF 都要这么措辞。
- **要拆开必须先加 CLI（--no-regen）并解耦 :3572**——那是 runtime 改动，本提案阶段禁止（task-3 边界），且按 docs/BC_SCORE_FORENSICS.md:7225 的教训一次只能动一个。
- 因此结局 2 的下一步**只有一格**，把唯一真正独立的开关「无尽火力」拆出来：

| 格 | 命令差异 | 局数 | 目的 |
|---|---|---|---|
| A2 | 同 A-on 但**去掉 --real-cd**（无尽火力开 + 敌人攻击开 + 禁止回复关） | 20 | 与 A-on 组成「真实CD」单开关对照 |

A-on vs A2 只差 --real-cd；A-on vs A-off 只差 --enemy-atk（连带 NO_REGEN）。两次 Δ 各归因一个开关，这是本代码能给出的最大分辨率。判据同 §2.2。
失败分支：三格全不显著 → 敌人攻击、真实CD、禁止回复三个开关都不是主因，验收③崩塌不在开关层。此时停所有在线 A/B，转离线审计（查 v21atk 受击批标签分布，docs/BC_SCORE_FORENSICS.md:8851 的路子），并在 HANDOFF 写明「开关层已排除」。

#### 结局 3 —— Δ 显著为正（还手臂反而更好）

判定：PLAN §1.3 里 h18fx0/1/2「hp_o 总降 0」（n=3）是噪声，不是开关效应。

下一步：回 docs/BC_SCORE_FORENSICS.md:7611-7627 七候选，只查 H1（受击打断）。

- 实测 h18fx0/1/2 的 casts 是 7 / 4 / 13（.tmp/plan_hitaudit.py）→ n=3 局、24 次出招，撑不起「总降 0」的结论。
- H1 判据 >70%，当前 51.2%（:7611-7627）。
- 命令：用结局 1 的 ab_protocol 输出，读 P5 variance 段（runtime/ab_protocol.py 的 stat() / analyze()），看受击拍前后 3 拍内出招是否被吞。

失败分支：H1 也否证 → 「受击打断」不可学（obs 无 hitstun 维，PLAN §3 记过 MI 0.070 bit、留出多数类 acc 0.383→0.263）→ 本轮收工，只出否证报告，不开新实验。

---

## 3. 候选 B / C：准入条件与一旦准入的完整执行

### 3.1 候选 B（--move-fix 重建主集 + 配对 A/B）

准入（三条全满足，否则绝对不做）

1. A 落结局 1（Δ<−2σ）——只有「受击场标签分布坏」被证实，B 才有意义。
2. A 的 on 臂内部 A/B 两臂 Δ 同号（否则 ckpt 不稳，B 的配对 A/B 也测不出）。
3. §4.4 的 hit/hp_o 口径审计已定稿（B 的判据要用 macro-recall，而 macro-recall 依赖标签质量）。

执行（先离线后在线）。B-1 离线建集 + 训练（约 10min + 3~4h）：

    py -u train/build_bc_atk.py --files FILES.txt --keep-still --keep-move --hist-move --move-fix --move-fix-eps 0.05 --out data/bc_atk_h52_mvfix79.npz
    py -u train/train_bc_num.py --npz data/bc_atk_h52_mvfix79.npz --epochs 250 --hidden 256 --split-key group --seed 0 --out ckpt/_h52_mvfix79_s0.pt

--move-fix 在 train/build_bc_atk.py:269-273，改标逻辑 :786-794，打印 :998-1002。--files 只接受 .cap/ 下文件名（:388），缺失 :391 打印后 return 3 → 必须显式给（build_bc_atk.py:162-172 记 v18nf 基线不可复现，没记 glob）。

三条硬阻断（做之前必须先测，测不过就不做）

| 阻断 | 实测值 | 结论 |
|---|---|---|
| B-1 判据分不清「起步慢」与「幽灵」 | lag=1 位移>0.05 占比 gate20 16.5%/14.9% = +1.6pt；lag2 +0.4；lag3 −0.2；lk1 lag1 7.0%/21.5% = −14.6pt（.tmp/plan_lag.py） | eps=0.05 在真数据上方向都不稳，改标规则本身没被验证 |
| B-2 这个开关从没上过线 | act_sha256[:16] 实测 bc_atk_v18nf_nl70/nl70c/nl70fix/hm79/hm79c 全 = 440f3c8123f6dc09(n=194923)；bc_atk_rcd_* 六个全 = 533a75635a9b(n=5794) | nl70fix 只重跑 states，actions 一列没变 → 等于新开关第一次登场，违反「一次只动一个」 |
| B-3 多数类基线被抬高 | gate20 无 fix still 795 / 基线 0.329 → 加 fix still 1895 / 基线 0.784（docs/BC_SCORE_FORENSICS.md:9072） | macro-recall 会因基线抬升而「看起来变好」，必须报每类 recall |

判据表（B 一旦做）

| 层级 | 判据 | 阈值 | 失败分支 |
|---|---|---|---|
| 主 | macro-recall 配对 Δ（fix 臂 − 旧臂） | >2σ 且 >0，且 3/3 seed 同号 | Δ>0 但 seed 不同号 → 报「不稳」，不做在线 |
| 辅 | 每类 recall 逐类列出 | 只报，不设阈值 | move 升、still 崩 → 改标把边界 still 抢了 |
| 辅 | 多数类基线 | 必须同时报 0.329 与 0.784 | 只报一个 = 混口径 |
| 辅 | 改标量核对 | train/build_bc_atk.py:45 MOVE=set(range(0,9)) 含 still(8)，真改标数 = MOVE 减 still | gate20 实测 {still_hit:676, move_hit:1100, total:1776} |
| 卫生 | 离线时间留出 bal 不得下降 | 对照 +0.0880（docs/BC_SCORE_FORENSICS.md:4718） | 下降 → 改标伤了时间泛化 |

机时：建集 10min + 5 折×250ep 约 3~4h。

> 【B2 未复核】这两个数是按旧拍价（0.13~0.20s/拍）估的。本轮实测开关臂拍价 0.792s/拍（.tmp/plan_wall2.log），若 B 的对照臂也带 --enemy-atk，机时需按 §2.1 的模型重算 —— 列入 §7「未完成 3」。

### 3.2 候选 C（真 CD 补齐 2~3 万拍 + 三臂）

准入（两条全满足）

1. A 落结局 2 且 A2 也不显著（A-on / A-off / A2 三个 Δ 全不过 2σ）—— 开关层排除后才轮到「观测/标签分布」层。
2. B 的准入条件不满足（A 没落结局 1）—— C 是 A、B 都走不通时的兜底。

现状缺口：现有 18580 行（realcd1 三批 155/320/2468 + realcd2 3006 + realcd3 6410 + realcd4 6066），需补到 2~3 万拍 → 还差 1~1.5 万拍 ≈ 60~100 局 ≈ 6~10h。且 realcd3/realcd4 是规则专家打的（probe 实测 takeover=False、无 bc_arm 列），不能当 BC 臂数据——C 的补采必须开 --bc-takeover。

执行：

    py -u runtime/autoplay.py --run 120 --hz 10 --tag h52rcd --episodes 60 --real-cd --skill-gate --atk-cd 0.40 --bc-takeover --bc-ckpt ckpt/_h13c70_s0.pt --bc-ckpt-alt ckpt/_h13c79_s0.pt > .cap/run_h52rcd.log 2>&1
    py -u train/build_bc_atk.py --files FILES_NF.txt   --keep-still --keep-move --out data/bc_atk_h52_nf.npz
    py -u train/build_bc_atk.py --files FILES_RCD.txt  --keep-still --keep-move --out data/bc_atk_h52_rcd.npz
    py -u train/build_bc_atk.py --files FILES_BOTH.txt --keep-still --keep-move --out data/bc_atk_h52_both.npz

判据表（C 一旦做）

| 层级 | 判据 | 阈值 | 出处 |
|---|---|---|---|
| 主 | 真CD留出 top1：rcd 臂 > nf 臂 | Δ > 2σ | docs/REAL_CD_FINDINGS.md |
| 辅1 | CD 未就绪率：nf 权重跨真CD 73.4% vs rcd 权重跨无尽 8.8% | 新臂必须落在 8.8% 侧 | 同上 |
| 辅2 | 出招率偏差：真权重 2.9pt vs 无尽权重 28.2pt | 新臂 ≤ 15pt | 同上 |
| 卫生 | 三臂共用同一份 val 索引 | 必须断言 np.array_equal(s42, s70[:,:42]) | runtime/ab_protocol.py P1；docs/BC_SCORE_FORENSICS.md:4630 曾用同一手法拦下 27676 行混口径 |

> 【B2 未复核】§3.2 的「60~100 局 ≈ 6~10h」是按旧拍价估的，本轮实测 0.792s/拍 → 若用 400 拍/局，100 局约 8.8h（不含固定开销），需按 §2.1 模型重算。

失败分支（最重要，且符合项目规律）：CD 位分布差 2~3 倍——v18nf col24..33 = 0.759/0.748/0.898/0.732/0.918/0.873/0.946/0.854/0.776/0.937 vs v19rcd2 = 0.346/0.189/0.285/0.613/0.290/0.277/0.775/0.284/0.287/0.288。若 rcd 臂 Δ 不显著 → 直接删 CD 位（回退到 24 维或 42 维），不要调权重。因为 docs/HANDOFF_1111.md 的规律是「减少需要学的才赢」，而 C 的成功路径（补数据、多一臂）恰恰是「增加需要同时学好的结构」，C 的失败分支才是符合规律的解。
另一条已证事实：realcd3/4 证明真CD下命中率正常（.tmp/plan_hitaudit.py：realcd3 hp降÷出招 3.24%，是 eA 的 12 倍），但 _v18nf_s0.pt 在真CD集 top1 从 0.626 塌到 0.265（docs/REAL_CD_FINDINGS.md）→ 是权重/分布问题，不是信息无用，删位前必须先分辨这两者。

---

## 4. 候选 A 判据本身的漏洞审计

### 4.1 配对单元：跨批配对不成立

runtime/ab_protocol.py 的 pairs_of() 逐文件按 ep 排序取相邻 A→B，跨文件不配（P1）。而 PLAN §2.1 的「Δ(还手−不还手)」天然是跨批的（A-on 新批 vs realcd3/4 旧批）→ 配对根本不存在。补充反证：realcd3/realcd4 连 bc_arm 列都没有，它们不构成「臂」，只构成「批」。

替代口径（本提案采用）：同批内 A/B 交替 + 同日另一批，两批只差一个 flag（§2.1）；σ 用 §4.2 的空对照，不用历史批间 sd。

### 4.2 σ 算法：n=2 批的 sd 不可用；改用同批空对照

PLAN §2.1 写「噪声底 σ 用 realcd3 vs realcd4 批间 sd，se=sd/√n」。三处问题：只有 2 批 → sd 自由度 1，任一局异常就会把它抬到天上；两批是 11-13 与 11-14 不同日期，混了日期效应（机器负载、面板延迟、对手初始位）；它们没跑过 hp_sanity，hp 语义与今天不同源（§0 F3/F4）。

替代：用 h51e_on 的 A/B 空对照（两臂策略相同，纯噪声）。逐局算 Δ_noise(ep)，取 sd(Δ_noise)/√n_eff，n_eff 取 min(臂 A 局数, 臂 B 局数)（当前 5 局里 A 3 / B 2）→ 每次收集都重算，这是长期资产。
另加一层保险：同日双批（A-on 20 局 + A-off 20 局）之间的批间比较用 Welch，不用配对 t（因为配对不存在）。

**本批实测的空对照只能分辨 >20pt**（§0.1）：Δ(A−B)=8.50pt / 二项 se=10.31pt / |Δ|/se=0.82。所以「σ 重算」不是文书工作，它直接决定这一轮能不能判 —— 见 §2.2 的设计功效表。

为什么「多跑局」优于「多跑拍」（方差分解，.tmp/plan_decomp.py → .tmp/plan_decomp.log，trim 34 拍、cast/ep≥3 的局）：

| 批 | 局 | 出招/局 | p | sd(局) | var_within | var_betw | ICC | τ |
|---|---|---|---|---|---|---|---|---|
| h51e_on | 12 | 7.7 | 39.1% | 24.8pt | 0.03107 | 0.03047 | **0.50** | 0.1745 |
| realcd3 | 20 | 22.5 | 93.1% | 8.6pt | 0.00285 | 0.00456 | 0.62 | 0.0675 |
| realcd4 | 20 | 21.9 | 85.9% | 11.1pt | 0.00553 | 0.00688 | 0.55 | 0.0829 |
| eA | 15 | 20.9 | 22.3% | 32.4pt | 0.00828 | 0.09666 | **0.92** | 0.3109 |
| eB | 24 | 17.5 | 21.4% | 28.0pt | 0.00962 | 0.06862 | 0.88 | 0.2620 |

ICC 0.49~0.92 → **局间方差占主导**，同一局内的拍高度相关（有效样本量 ≈ 局数 × 1/(1+(m−1)ICC)，m=每局窗口数）。这正是 §2.2 不把「拍」当单元、也不把「局」当单元而用「局内窗口 + 局级聚合」的原因：窗口保留局内信息，但统计量必须在局级聚合后才做检验。

### 4.3 射程内出招的定义：必须逐招查表

实测（.tmp/plan_audit2.py）：

| 批 | 扁平 3.00 | 逐招表 | 差 | 主要误判 |
|---|---|---|---|---|
| realcd3 | 542 | 534 | −8 | skill3 flat_in ×7 |
| realcd4 | 516 | 511 | −5 | c1La×4 / skill1 flat_out×4 / skill3×4 |
| altA | 903 | 853 | −50 | skill3 flat_in ×50 |
| eA | 350 | 355 | +5 | skill1 flat_out ×11 |
| eB | 516 | 506 | −10 | skill3×16 / skill1×14 |

扁平 3.00 把 skill3（上限 2.20、下限 0.90）、c1c2（1.50）、c1La（2.00）全算成「射程内」。altA 里 50 次 skill3 误判 = cast_in 的 5.5%，而 altA 的 skill3 占比本就 12%（动作构成实测：altA skill1 20% / c3c2 16% / skill3 12%；realcd3 attack 27%；eA skill1 33%）→ 臂间动作构成不同，扁平射程就把「动作构成差异」变成了「射程内出招数差异」（Simpson 型混杂）。结论：主判据 M 的射程必须调 runtime/autoplay.py:1816-1817 的逐招表，并同时报动作构成（G0-7）。

### 4.4 hit 列与 hp_o 下降：两个口径差 12~23 倍，不能混

hit 不是「命中」，是归因成功：runtime/autoplay.py:4513 if dd > HIT_EPS（HIT_EPS=0.0015，:103）→ :4524/:4526 反向扫 pend 用 _lagmin/_lagmax 卡窗口 → :4533 pend[_best]["hit"]=True；找不到主人就落 :4536 total["ambient"] += dd；未归因拍 :4473 写 "dmg":0.0,"hit":False。

实测（.tmp/plan_hitaudit.py）：

| 批 | 局 | 出招拍 | hp_o 总降 | 日志 Σdmg | hit 列占比 | hp降÷出招 |
|---|---|---|---|---|---|---|
| realcd3 | 20 | 586 | 18.9683 | 17.9826 | 58.2% | 3.24% |
| realcd4 | 20 | 571 | 17.7731 | 16.8887 | 52.2% | 3.11% |
| altA | 32 | 1033 | 25.8244 | 23.6363 | 37.9% | 2.50% |
| altB | 24 | 628 | 16.0882 | 14.4259 | 34.9% | 2.56% |
| eA | 16 | 463 | 1.2045 | 1.1889 | 5.6% | 0.26% |
| eB | 32 | 680 | 1.5683 | 1.5488 | 4.9% | 0.23% |
| h18fx0/1/2 | 1/1/1 | 7/4/13 | 0.0000 | 0.0000 | 0.0% | 0.00% |

两条结论：

1. hp_o 总降 ≈ 日志 Σdmg（差 5~8%，可解释为 hp_bad 钳制 + 末拍未落盘）→ §43 修复后 hp_o 列语义可信，可当主判据的分子。
2. hit 列（58.2% vs 5.6%）与 hp降÷出招（3.24% vs 0.26%）差 12~23 倍 → hit 列在同臂内是「归因成功率」，跨臂比较时它混了「动作构成」与「归因窗口」两个因素。docs/BC_SCORE_FORENSICS.md §42.2 的 40.0%/2.3% 是 hit 列 ÷ 出招拍，下一轮必须并列报 hp_o 下降口径，否则又是在报一个没被控制的变量。

### 4.5 补充漏洞：hp 交换窗口与「禁止回复」非单调

- hp 交换窗口（§0 F3）：.cap/run_h51e_on.log:18 ep0 判反交换 → ep0 前半段的 hp_o 实际是原 hp_s。规则：跑前把 models/hp_side.json 的 how 清成空或新探针；或跑后丢弃第一个交换局及之前所有局。注意 runtime/hp_sanity.py:181 只在「判反并交换」时写 how，判定正确时不写 → how 不含交换字样不等于自检没跑（不能反推）。
- 「禁止回复」不是独立变量（§2.4 结局 2）：runtime/autoplay.py:3572 `NO_REGEN = not enemy_atk`，CLI 无 --no-regen。故 A-on 臂一定回血、A-off 臂一定不回血，两臂的 hp 分子口径天然不同源。这是本轮唯一无法用命令消除的混杂，只能在结论里写成复合开关。
- 禁止回复=关时 hp 非单调：realcd3/4、altA-C、eA/eB 共 39836 行 hp_o 上跳（>+0.02）计数全 0（.tmp/plan_audit2.py）→ 这些批「禁止回复」生效。但 A-on 批（禁止回复=关，log:16）必然回血，dd = max(0.0, prev_o - o2)（:4330）会把回血后的一小段掉血算成命中。→ A-on 的转化率必须同时报「剔除回血窗口后的版本」，否则 on/off 两臂分子定义不同源。

### 4.6 坐标质量退化：h51e_on 的 dist 口径本身差一档

.tmp/plan_locdeg.py → .tmp/plan_locdeg.log（self 的 y≈z 占比 = 坐标退化的硬标志；dist 中位；dist>5 / dist>10 占比）：

| 批 | self y≈z 占比 | dist 中位 | dist>5 | dist>10 |
|---|---|---|---|---|
| **h51e_on** | **51.6%** | **3.52** | **32.6%** | **12.1%** |
| realcd3 | 92.7% | 1.69 | 18.5% | 0.8% |
| realcd4 | 91.6% | 1.62 | 14.1% | 2.4% |
| altB | 92.1% | 1.63 | 9.6% | 0.7% |
| eA | 48.0% | 1.86 | 9.1% | 1.4% |
| eB | 42.9% | 1.69 | 6.5% | 0.4% |

h51e_on 的 self 坐标有一半拍是退化解（y≈z），dist 中位 3.52 是木桩批的 2.1 倍，dist>10 占 12.1%（木桩批 0.4~2.4%）。**任何「射程内」口径在 dist 被放大的批里都会被系统性改写**：射程判定就是 dist ≤ REACH_CAP，dist 噪声直接把 cast_in 往下压。→ 这不是「模型不行」，是口径在漂。此项已并入 G0-9 的场指纹。注意 eA/eB 也低（48%/43%），说明这不是 h51e_on 独有，而是「开敌人攻击/受击场」这一族批的共同特征 —— §0 F4 讲的「场」不只是 hp_s，还包括坐标质量。

### 4.7 动作构成：skill-gate 把 attack 顶到 72%，与任何历史批都不可比

.tmp/plan_mix.py → .tmp/plan_mix.log（每 100 行的出招密度 / attack 占比 / top3）：

| 批 | 行 | 出招 | 招/100 行 | attack 占比 | top3 |
|---|---|---|---|---|---|
| h51e_on | 1773 | 228 | 12.9 | **72%** | attack 72% / sub 11% / c3c2 6% |
| realcd3 | 6410 | 586 | 9.1 | 27% | attack 27% / c3a 8% / c3c2 8% |
| realcd4 | 6066 | 571 | 9.4 | 28% | attack 28% / c3a 9% / c3c2 8% |
| altA | 8293 | 1033 | 12.5 | 3% | skill1 20% / c3c2 16% / skill3 12% |
| altB | 6724 | 628 | 9.3 | 3% | c3c2 22% / skill1 17% / skill3 15% |
| eA | 3923 | 463 | 11.8 | 6% | skill1 33% / c3a 14% / c1c2 13% |
| eB | 8420 | 680 | 8.1 | 5% | c3a 24% / c1c2 20% / skill1 18% |

**出招密度全批同源（8.1~12.9 招/100 行）**，所以「h51e_on 出招率只有历史批 1/3」这个说法是局长差造成的假象，不成立。真正的差异是**动作构成**：--skill-gate 生效（log:3、log:11 `[bands] [1.0, 1.5] (skill_gate=True)`；GATE_BANDS 默认 [0.6,1.2,2.0,3.0,4.2,5.5] 见 runtime/autoplay.py:813，本批被截成 [1.0,1.5]）→ 技能只剩 6%，平 A 独占 72%。

后果：平 A 的射程 3.00 / LAG_MAX 34 与 skill1（4.00/24）、skill3（2.20/24）完全不同 → **转化率在动作构成不同的批之间不可比**。这是 G0-7 要「动作构成随判据一并报」的量化理由，也是 A-on/A-off 必须同开关集的唯一原因（A-off 只删 --enemy-atk，skill-gate 保留 → 构成可比）。

### 4.8 adb 超时 → 局间回血 → 下一局开局血条

.cap/run_h51e_on.log:128-132 连续 5 行：

    [adb_act] FAIL rc=-9 input tap 2289 1182 | timeout

出处：runtime/adb_act.py:77 `def _adb(args, timeout=8.0)`、:84 `return -9, "", "timeout"`、:114 `print("[adb_act] FAIL rc=%s %s | %s" ...)`。

机理链（每环都有代码/数据）：adb 超时 → 出招没落地 → 与 hp_o 打到 0 的局叠加 → continue 到下一局（runtime/autoplay.py:4566-4568）→ 下一局开局调 P.summon_enemy()（runtime/autoplay.py:3753/3755），而它只 R.tap(*BTN_MOVE_ENEMY) 传送、**不回血**（runtime/panel.py:121-127）→ 下一局 hp_o[0] 就是上一局残留值。实测 ep18/ep19 开局血 0.503/0.822，与 adb 五连败在时间上吻合【因果需核实，机理链完整】。

→ G0-8「每局 hp_o[0]≥0.98」挡的就是这条链。若连续两轮不过，说明面板复位本身坏了，此时唯一正确动作是**重启模拟器后重跑**，不是降低闸门。

---

## 5. 本轮绝对不做清单（每条带出处）

| # | 不做 | 出处 |
|---|---|---|
| N-1 | 不做 --use-obs50 | PLAN §3 记两次失败；obs70=obs42+hist28 是唯一稳赢（+0.0316±0.0034，2σ 0.0069，docs/HANDOFF_1111.md） |
| N-2 | 不做 --hist-coarse / 加深历史 h2/h3 | 5 折 Δ+0.0284±0.0163 不显著；h2/h3 不赢（docs/HANDOFF_1111.md、PLAN §3） |
| N-3 | 不做多任务辅助头 / 样本加权 / 两级级联 | 8 族 λ=0/0.3/0.7 全不显著；rewards>0 加权 lin 显著变差；级联 dim70 Δ−0.0227 / dim42 −0.0568（docs/HANDOFF_1111.md） |
| N-4 | 不重测摇杆/坐标 | docs/ROUND34_HYPOTHESES.md |
| N-5 | 不再调 --atk-cd 数值 | docs/ROUND34_HYPOTHESES.md；本轮 0.40 是配置指纹一部分（G0-5），调它 = 多一个变量 |
| N-6 | 不拿「每命中伤害」当唯一判据 | docs/ROUND34_HYPOTHESES.md |
| N-7 | 不用离线 balacc 当下一轮判据主项 | docs/BC_SCORE_FORENSICS.md:4640/:4118（离线 3/3 过线、+0.1000±0.0075），线上却 c79 出招只有 c70 的 43%、伤害 24%（:4848）——离线指标已被证明不能预测线上 |
| N-8 | 不在 H1 未复核前开新结构实验 | docs/BC_SCORE_FORENSICS.md:7611-7627 七候选只否证不立新；H1 51.2% < 70% |
| N-9 | 本提案阶段不改 runtime/ train/ models/ 任何文件 | task-3 描述「禁止」 |
| N-10 | 不用 altA 当 c70 臂、不用 h18fx0 当 c79 臂 | 本轮新证据：altA 全 8293 行 bc_src=None、h18fx0 全 120 行 None（.tmp/plan_audit2.py）→ 这两批根本没加载 BCActor |
| N-11 | 不用 .tmp/plan_hitrate.py 的自动猜列 | PLAN §1.4 已作废：在 eA/eB 判反；自动猜列语义 = 换一个没被控制的变量 |
| N-12 | 不引用 gate20/lk1 的开关状态做新对照 | 本机 .cap 下 gate20.log / lk1.log 不存在（只有 .jsonl）→ 只能引 docs/BC_SCORE_FORENSICS.md 行号，不能在提案里当「已复核」 |
| N-13 | 不在同一轮同时改「开关」和「训练集」 | docs/BC_SCORE_FORENSICS.md:7225 的核心教训；A 是开关、B 是训练集，必须串行 |
| N-14 | 不用 hit 列做跨臂主判据 | §4.4：hit 是归因成功，非命中；与 hp_o 口径差 12~23 倍 |
| N-15 | 不用 --run 120 做任何对照臂 | §0 F7：45% 局在 hp_o=0 处被截断，局长不可比；固定 100 拍窗口只凑得出 11 个；对照批本是 400（realcd3/4）或 300（altA/B、eA/eB） |
| N-16 | 不拿 models/hp_side.json 当「缺口已补」 | 22:44:30 版 pid=2164 vs 实测 2302 → 整份被 nrt_state.load() 跳过（.cap/v_side_pid.log [3] False / [6] None）。文件存在 ≠ 生效 |
| N-17 | 不用未做右删失的窗口当单元 | runtime/autoplay.py:3836-3918 的 _lagmax 最大 36（summon），末段 36 拍内出招的命中窗口被下一窗截断，不减会人为压低该窗转化率 |
| N-18 | 不把「Δ 不显著」写成「开关无效」 | §2.2 设计表：400×20 只能分辨 12.8pt。不显著 = 「小于本设计下限」，结论里必须写明下限值 |

---

## 6. 一页摘要（给 lead）

1. h51e_on 全 20 局不是 A/B：没 --bc-takeover，bc_src = {exp: 1773/1773}，两臂同策略（bc_arm A 949 / B 824 只差记录列）→ 只能当空对照估 σ，不能判 Δ。
2. PLAN §1.4 的 hp_side 缺口只补到「文件」，没补到「生效」：22:44:30 版 how 已含交换字样，但 pid=2164 ≠ 实测 2302 → 整份被跳过（.cap/v_side_pid.log [3] False / [6] None）。别拿它当已修复（N-16）。
3. 正确做法：同日同代码两批，**各 20 局 × 400 拍**（不是 120：45% 局在 hp_o=0 被截断、12.8pt 才是本设计可分辨下限），只差 --enemy-atk；机时约 2.1h/臂、两臂 4.2h（实测拍价 0.792s）。
4. 主判据 = 固定 100 拍窗口 + 末 36 拍右删失 + 逐招射程表 + hp_o 下降（不是 hit 列、不是扁平 3.00、不是「下一拍」）；统计量在局级聚合后做 Welch，均值与中位同号才算。
5. 换定义结论会翻：eA 的 4.3% 变 30.3%（next → win）；且批间不可比——h51e_on 58.6%、木桩批 85~95%、受击场 0~15%，三种场三套数。
6. σ 不许用 realcd3/4 的 2 批 sd（自由度 1）。空对照实测 Δ=8.50pt / se=10.31pt / |Δ|/se=0.82 → n_cast≈100 量级只能分辨 >20pt；ICC 0.49~0.92 说明**多跑局优于多跑拍**。
7. 三结局：显著负 → 归因结案 + 转 B（B 的唯一合法准入）；不显著（预期，但仅当 |Δ|<12.8pt 才可称「小于本设计下限」）→ 只补 A2 一格（去 --real-cd）拆「真实CD」；显著正 → 只查 H1，H1 也否证则收工出否证报告。
8. B/C 准入：B 要 A 落结局 1，且三条硬阻断（eps 0.05 −14.6pt 方向不稳、act_sha256 证明 nl70fix 没改 actions、多数类基线 0.329→0.784）；C 要 A 三格全不显著且 B 无资格，失败分支是删 CD 位（符合「减少需要学的才赢」）。
9. 本轮实际暴露 6 类新未受控变量，全部写进 G0：代码版本（F4 四行 banner）、局起点血条（F5，0/20 达标）、局间回血（F6）、局长不齐（F7）、坐标退化（4.6，y≈z 51.6% vs 92.7%）、动作构成（4.7，attack 72% vs 3~28%）。G0-8~G0-11 都能在开跑 60 秒内用一条断言判掉整批。
10. 今天必须守：hb_live 停、--bc-takeover 加、bc_src≥90%、配置指纹双证（[prep] 文字 + 开关像素三元组）、hp 交换局作废、每局 hp_o[0]≥0.98、打满率<95% 就重跑。

---

## 7. 修订状态（B2 · 截至 m00529 停机）

本文件是 task-3 原始提案（2026-11-16 早）经 task-8「提案修订 B2」修订后的版本。停机时（lead m00529，电脑将关机）的状态：

**已完成**

| # | 修订 | 位置 |
|---|---|---|
| 1 | 证据头换成 h51e_on 全批（1773 行 / 20 局），F1/F2 重算 | §0 |
| 2 | F3 改成「hp_side.json 文件已写但 pid 失配、不生效」 | §0 |
| 3 | 新增 F5（局起点血条 0/20）、F6（回血只发生在局间）、F7（45% 局被截断） | §0 |
| 4 | §0.1 换成实测空对照（Δ 8.50pt / se 10.31pt / \|Δ\|/se 0.82） | §0.1 |
| 5 | G0-4 三件套、G0-5 双证（像素三元组）、G0-6 扩到四行 banner | §1 |
| 6 | 新增 G0-8（hp_o[0]≥0.98）、G0-9（hp_s 指纹）、G0-10（自检 0 失败）、G0-11（打满率） | §1 |
| 7 | 臂表 --run 120 → 400，机时 45min → 2.1h/臂，附「为什么 400」四行理由 + 实测拍价模型 | §2.1 |
| 8 | 单元 局→固定 100 拍窗口（右删失 36），统计量改逐窗加权 + 均值/中位双报 | §2.2 |
| 9 | 新增设计功效表（120/20→16.3pt … 400/20→12.8pt … 400/40→9.0pt） | §2.2 |
| 10 | A-aux1 口径改成逐窗 | §2.3 |
| 11 | 决策树：G0 七条→十一条、400 拍、+G0-8..11、结局 2 标注 12.8pt 下限 | §2.4 |
| 12 | σ 段补 ICC 方差分解表与「多跑局优于多跑拍」的量化依据 | §4.2 |
| 13 | 新增 4.6 坐标退化 / 4.7 动作构成 / 4.8 adb 超时链 | §4 |
| 14 | 新增 N-15..N-18 | §5 |
| 15 | 十条摘要按上述全部重写 | §6 |

**未完成（下次接着做）**

1. **G0 的自动断言还没写成脚本**。本文件只说「开跑 60 秒内能用一条 python 断言判掉整批」，但 `scripts/gate0_check.py` 并不存在（scripts/ 下无此文件）。下次第一件事：写它，输入 `.cap/<tag>.log` + `.cap/teach-*-<tag>.jsonl`，输出 PASS/FAIL 十项。
2. **§2.4 结局 2 的 A2 格命令只写了「同 A-on 但去掉 --real-cd」，没写成可复制整行**。需要补成和三臂表同样的格式（含 --tag h52a2、输出重定向、局数拍数）。
3. **候选 B/C 的命令行没有按 400 拍/新窗口口径复核过**（§3.1/§3.2 里还写着旧机时 10min+3~4h 与 60~100 局 6~10h）。这两个数是按旧拍价估的，A-off 实测 0.200s/拍后需要重算。
4. **proposer 没有跑任何设备操作**：本轮全部证据来自已落盘的 .cap/*.jsonl 与 *.log，以及 runtime/ 的静态阅读。任何需要新采数据的结论都还只是设计，未验证。
5. h51e_on 那批**不能**当 A-on 臂复用（没接管、开关集不同、局起点残血）—— 下一次 A-on 必须是全新一批。

**证据清单**（全部可复查，脚本在 .tmp/，均为只读）

| 用途 | 脚本 | 产出 |
|---|---|---|
| 全批基本量 | .tmp/plan_b2facts.py | .tmp/plan_b2facts.log |
| 空对照 Δ 与 z | .tmp/plan_emptyctl.py | .tmp/plan_emptyctl.log |
| 方差分解 ICC | .tmp/plan_decomp.py | .tmp/plan_decomp.log |
| 设计功效 / 机时 | .tmp/plan_power2.py | .tmp/plan_power2.log |
| 拍价与固定开销 | .tmp/plan_wall2.py | .tmp/plan_wall2.log |
| 局长上限与打满率 | .tmp/plan_eplim.py | .tmp/plan_eplim.log |
| 局起点血条 | .tmp/plan_carry.py / .tmp/plan_hpdetail.py / .tmp/plan_epgate.py | 同名 .log |
| 回血与上跳 | .tmp/plan_hpup.py / .tmp/plan_regen.py | 同名 .log |
| 坐标退化 | .tmp/plan_locdeg.py | .tmp/plan_locdeg.log |
| 动作构成 | .tmp/plan_mix.py / .tmp/plan_mix2.py | 同名 .log |
| 100 拍窗口 | .tmp/plan_winunit.py | .tmp/plan_winunit.log |
| win 定义转化率 | .tmp/plan_h51conv.py / .tmp/plan_sigma2.py | 同名 .log |
| hp_s 指纹 | .tmp/plan_hps.py | .tmp/plan_hps.log |

> 停机说明：设备侧本轮未做任何新采集，无 python 采集进程需要 kill（本会话后台 job 列表为空）。下次开工从上面「未完成 1」（写 `scripts/gate0_check.py`）接着做。

