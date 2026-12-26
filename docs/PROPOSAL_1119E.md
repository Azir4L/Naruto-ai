
# PROPOSAL_1119E —— 下一轮采什么、判什么

- 作者：proposer（受 lead 委派）；日期 2026-11-19 20:45
- 仓库：<PROJECT_ROOT>
- 本文件所有数字都是我自己读 `.cap/*.jsonl` 算出来的，复算脚本见 §7；所有结论带 `路径:行号`。
- 本轮**没有**碰设备、没有跑采集、没有改 `runtime/`。只新增本文件与 `.tmp/` 下 9 个脚本。

---

## 0. 结论（只看这一段也够）

1. **推荐课程 ①：纯被动木桩练命中，但把每局拍数从 80 砍到 40**（`--run 40 --episodes 6`）。
2. **一句话理由**：1119c 那批的 8 发攻击 **8 发全中**、每发 0.0762、攻击时距离中位 0.34/0.41——命中本身不是问题；问题是 **72.5% 的拍根本打不了**：对手坐标整段丢失（`loc.opp=null`、`dist=null`）→ 专家被 `why=pos_wait` 强制返 still（`runtime/autoplay.py:2639-2641`）。80 拍里只有 44 拍是活的，而 8 次命中全在那 44 拍里。
3. **最关键的一条阈值**：**`dist_ok`（`loc.dist` 非 null 的拍占比）≥ 95%**。跌破立刻停采。
   `pos_ok` **不能**替代它——1119c 的 `pos_ok` 是 96.9%（看着很好），`dist_ok` 只有 **27.5%**。
4. 课程 ③（敌人攻击全开 + 长局）**已经在本仓库被否证**，不要重跑，理由见 §4。

---

## 1. 先修正三条既有结论（不改这三条，下一轮还会采空）

### 1.1 「BC 策略退化，bc_act=8 占 90.6%」是**影子统计**，不是现场行为

- `.cap/teach-1119-203413-smoke_1119c_noatk.jsonl` 160 行 **`bc_src` 全部是 `"exp"`**。
- `bc_src` 只有两个取值：影子记录写 `"exp"`（`runtime/autoplay.py:4104`），BC 真接管才写 `"bc"`（`runtime/autoplay.py:4193`）；接管开关是 `--bc-takeover`（`runtime/autoplay.py:4756`、`4836-4838`）。
- 对应的运行日志（`.cap/smoke_1119c.log`，UTF-16LE）写的是 `[bc] 并行记录已启用 ep=0 arm=A ckpt=_h13c70_s0.pt`，**不是** `[bc] ★ 接管模式`。
- 所以 `bc_act=8`（145/160 = 90.6%）的含义是「**如果**让 BC 接管，它 90.6% 的拍会站桩」，真实的击键全部来自脚本专家。
- 附带风险信号：`bc_p` 均值 0.943，`bc_top` 里有 59 行是 `8:1.00`——BC 对「站桩」是**满置信度**，不是犹豫。真接管前必须解决这个过度自信。

> 推论：**不要再把 1119c 的低命中记到「BC 退化」账上**。那一批是专家驱动的，问题是坐标。

### 1.2 `still` 85.6% 的真因是「坐标 None → 强制兜底」，不是策略选择

- `runtime/autoplay.py:2639-2641`：
  ```python
  if me is None or them is None or st.get("dist") is None:
      self.why = "pos_wait"
      return 8, "still"
  ```
- 1119c 实测：`why=pos_wait` **114 拍 / 160 = 71.2%**；这 114 拍**全部** `loc.opp=null` 且 `dist=null`。
- 与 `aname=="still"` 137 拍对照：still 里 114 拍（83%）是坐标兜底，真正的「策略性站桩」只有 23 拍。

### 1.3 坐标丢失是**成段、且同局内不再恢复**的（这是本轮最重要的发现）

| 局 | 首次 `dist=null` | 之前的 `pos_ok=False` | 丢失持续 |
|---|---|---|---|
| ep0 | t=24 | t=23 `pos_why="box"`（dist 还有 0.891） | t24…t79 = **56 拍** |
| ep1 | t=20 | t=16/17/18/19 `pos_why="box"` | t20…t79 = **60 拍** |

- 即：**先出现 `box` 毒值 1~4 拍，紧接着对手对象彻底丢失，整局剩余时间全部返 still**。
- 1119c 的 8 个命中帧（ep0 t=7/10/13/15/17，ep1 t=1/6/8）**全部发生在丢失之前**。
- 这不是偶发：lead 正在跑的 `.cap/teach-1119-203818-h51f_noatk.jsonl` 用的是同一套参数（`.cap/run_h51f_noatk.log`：`[bands] [1.0, 1.5]`、`[prep] 敌人攻击=关 禁止回复=开`、20 局），第 1 局 t=60 的进度行就已经是 `still dist ?`（`?` = dist 为 None），**同一个病**。
- 反证：`.cap/teach-1119-203015-smoke_1119b.jsonl`（敌人攻击=开）**0 次 box、0 拍丢失、`dist_ok`=100%**。所以不是 pid/坐标源坏了，是「被动木桩 + 我方连招把木桩推出盒」这条路径把 `opp_track` 弄丢了。

> 含义：**课程必须按「丢失前能打多少拍」来设计**，而不是按「一局多长」来设计。

---

## 2. A. 课程设计（3 个候选）

### 2.0 三个开关与它们唯一的合法写法

| 开关 | 坐标 | 定义处 | 怎么置位 |
|---|---|---|---|
| 敌人攻击 | `SW_ENEMY_ATK=(389, 290)` | `runtime/panel.py:24`（`ROW1=290`）、`:29` | `--enemy-atk`（`runtime/autoplay.py:4706`、`:3588`） |
| 无尽火力 | `SW_INF_FIRE=(629, 290)` | `runtime/panel.py:30` | `--real-cd` **关掉它**（`runtime/autoplay.py:3587`） |
| 禁止回复 | `SW_NO_REGEN=(1167, 290)` | `runtime/panel.py:32` | 由 `--enemy-atk` **反着**设（`runtime/autoplay.py:3590`） |

★ **硬耦合**：`runtime/autoplay.py:3587-3590`
```python
_P.set_switch(_P.SW_INF_FIRE,  not real_cd)
_P.set_switch(_P.SW_ENEMY_ATK, bool(enemy_atk))
_P.set_switch(_P.SW_NO_REGEN,  not bool(enemy_atk))   # :3589 注释：敌攻开着必须允许回血
```
所以「**敌人攻击开 + 禁止回复（木桩不回血）**」这个组合在 CLI 上**不存在**，要它只能改 `runtime/`（本轮禁止）。
另外 `runtime/hp_sanity.py:312-341` 会在**每局开头**临时把 `SW_ENEMY_ATK` 关掉、`SW_NO_REGEN` 打开，跑完再恢复原值——任何「局内手动切 389」的方案都会被这段探测覆盖，必须避开每局前约 3 秒。

---

### 课程 ① 纯被动木桩练命中（**推荐，先跑这个**）

- **开关**：敌攻 `389` = **关**；无尽火力 `629` = **关**（靠 `--real-cd`）；禁止回复 `1167` = **开**（不传 `--enemy-atk` 时自动如此）。
- **为什么改局长**：由 §1.3，一局只有前约 20 拍是真能打的。`--run 80` 会把 3/4 的机器时间花在 `pos_wait` 上；`--run 40` 让「有效拍/总拍」从 27.5% 提到约 50%。
- **命令**（在仓库根 `<PROJECT_ROOT>` 下执行）：
  ```
  python runtime\autoplay.py --run 40 --hz 10 --tag c1_hit --episodes 6 --real-cd --skill-gate --atk-cd 0.4 --bands 0.6,1.0 --band-hold 20 --fix-start --bc-ckpt ckpt\_h13c70_s0.pt --bc-ckpt-alt ckpt\_h13c79_s0.pt
  ```
  参数全部真实存在：`--run` `runtime/autoplay.py:4689`、`--hz` `:4691`、`--tag` `:4692`、`--episodes` `:4693`、`--real-cd` `:4708`、`--skill-gate` `:4767`、`--atk-cd` `:4773`、`--bands` `:4700`、`--band-hold` `:4704`、`--fix-start` `:4781`、`--bc-ckpt` `:4751`、`--bc-ckpt-alt` `:4749`。
  两个 ckpt 是 1119c 实际在用的（`.cap/smoke_1119c.log`：偶局 `_h13c70_s0.pt` in_dim=70 / 奇局 `_h13c79_s0.pt` in_dim=79）。`--episodes` 必须偶数，否则两臂局数不等（`runtime/autoplay.py:4833-4835` 会警告）。
- **相对 1119c 改了什么**：`--run 80→40`（+`--episodes 2→6`）、`--bands 1.0,1.5→0.6,1.0`（1119c 的命中全在 dist<1.6，7/8 在 <0.9，band 却挂在 1.0~1.5，等于逼专家站在次优距离）、`--band-hold 40→20`（少等）、加 `--fix-start`（`runtime/autoplay.py:4781`：开局把站位钉在 x=0,dep=0 再召唤，压低「召唤时贴墙」造成的 dist 毒值）。
- **预计拍数**：6 局 × 40 拍 = **240 拍**（每局约 4.0 s + 复位/召唤约 2.5 s ≈ 全程 40 s）。按 1119c 的活拍率（44/160）保守估计，可供训练的「有对手坐标」拍约 **110~130 拍**。
- **判据**：§3 的 C1 组。

### 课程 ② 木桩 + 限定反击（保留，但**只能靠缩短局长**近似）

- **诚实的说明**：「限定反击」（前 N 拍木桩不还手、后 N 拍还手）**在现有 CLI 里表达不出来**。`--enemy-atk`（`runtime/autoplay.py:4706`）是布尔、一次性写盘（`:3588`），没有时间窗参数；局内手动切 `389` 会被 `runtime/hp_sanity.py:312-341` 的每局探测覆盖。要真做，必须改 `runtime/` 或由人在每局第 3 秒后手动切——本轮都不做。
- **能做的近似**：敌攻全开，但**每局只跑 40 拍**，靠局间复位把血补回来。
- **开关**：`389` = **开**；`629` = **关**（`--real-cd`）；`1167` = **关**（被 `--enemy-atk` 强制，`:3590`）。
- **命令**：
  ```
  python runtime\autoplay.py --run 40 --hz 10 --tag c2_press --episodes 6 --real-cd --enemy-atk --skill-gate --atk-cd 0.4 --bands 0.6,1.0 --band-hold 20 --fix-start --bc-ckpt ckpt\_h13c70_s0.pt --bc-ckpt-alt ckpt\_h13c79_s0.pt
  ```
- **可行性依据（也是它最大的风险）**：1119b 里我方掉血速率约 **0.048 / 秒**（ep0：0.3832→0.0973 共 60 拍 / 6 s）；局间复位能补回一部分（ep0 末 0.0973 → ep1 起 0.5818，**+0.48**）。若 40 拍（4 s）掉 0.19、局间补 0.48，则 6 局可持续；这只在「复位回血够快」时成立，所以判据里必须钉 `hp_s` 末值。
- **预计拍数**：6 局 × 40 拍 = **240 拍**，其中约 **80~100 拍**处于被反击压力下（1119b 的 still 只有 44.4%，专家被压着会动）。
- **判据**：§3 的 C2 组（在 C1 之上加「不许死人」）。

### 课程 ③ 敌人攻击全开（**不做，已证否**）

- 开关：`389` 开 / `629` 关 / `1167` 关；命令形如 `--run 80 --episodes 2 --enemy-atk`，即 1119b 原样。
- 为什么不做：见 §4。**0 命中、0 伤害、两局都被打死、拍数跑不满**。重跑只会再产一批废数据。

---

## 3. B. 判据（可复算）

### 3.1 字段来源（先确认真实字段名）

`.cap/*.jsonl` 每行 33 个键，由 `runtime/autoplay.py:4007 _flush()` 白名单式重建（`:4008-4049`）：

`t, ep, action, aname, obs, obs34, obs35, obs40, obs42, reward, want, starve, recov, why, stuck, hp_s, hp_o, dmg, hit, orbs, orbs_o, loc{self,opp,dist}, pos_ok, pos_why, jump, cn, hk, bc_act, bc_p, bc_top, bc_arm, bc_src, lag`

- `loc.opp` 与 `loc.dist` **可以是 `null`**（对手对象丢失时）——这是本轮判据的核心信号。
- `loc.self` 可以是 3 元组；不要用它自己算距离，用 `loc.dist`（投影毒值时它是对的、y 值是错的）。
- ★ `hit`/`dmg` 是 **hp_o 的逐拍差分**：`dd = prev_o - now_o; if dd > HIT_EPS(0.0015): hits+=1; dealt+=dd`（`runtime/autoplay.py:103`、`:3366-3384`）。**一次攻击的伤害会跨多拍落地**，所以 `hit` 帧数 可能 **大于** 攻击动作帧数（1119c 就是 8 > 6，比值 1.33）。→ **`hit帧/攻击帧` 不能当命中率**。
- 若 hp 侧别反了（`hp_o` 实际指我方），`dmg` 列记的就是 `dmg_taken`（`runtime/autoplay.py:3758-3763`，实测差 10.2 倍）。本两批已用 `hp_s` 恒 1.0 / `hp_o` 单调下降交叉确认侧别没反。

### 3.2 定义与公式

```
ATK   = {attack, skill1, skill2, skill3, ult_a, ult_b, ult_c, c1a, c1c2, c2a, c3a, c3c2, c1La, c3La}
A     = #{aname ∈ ATK}                      每局攻击发起帧
H     = #{hit == true}
D     = Σ dmg
DPA   = D / A                               「每发伤害」← 主判据（跨拍副作用被分母摊平）
still%    = #{aname=="still"} / n * 100
poswait%  = #{why=="pos_wait"} / n * 100   ← 坐标兜底占比，单独列，不要混进 still 里解释
dist_ok%  = #{loc.dist != null} / n * 100  ← ★ 真正的采集有效率
pos_ok%   = #{pos_ok == true} / n * 100    ← 只反映 box/jump 毒值，不反映「丢失」
box帧     = #{pos_why == "box"}
hp_s 轨迹 = 每局首行 hp_s → 末行 hp_s
拍/局     = 每局行数（提前死亡/中断会少于 --run）
```

### 3.3 阈值与含义

**C1（课程 ①）**

| # | 判据 | 算法 | 阈值 | 达标含义 | 不达标含义 |
|---|---|---|---|---|---|
| 1 | `dist_ok` | 上式 | **≥ 95%** | 坐标链在整批里可用，数据能用于训练 | 采集中断：先修坐标，别再改课程难度 |
| 2 | `box帧` | `#{pos_why=="box"}` | **== 0** | 没有投影毒值 | 有 box → 该局后半段必然全废（§1.3），本批作废 |
| 3 | `pos_ok` | 上式 | ≥ 95% | box/jump 未超限 | 坐标源在抖 |
| 4 | `still%` | 上式 | ≤ 70% | 专家有动作 | 空转（1119c = 85.6%，其中 71.2% 是坐标兜底） |
| 5 | `DPA` | D/A | **≥ 0.0500**（基线 0.0762） | 每发都能打出约半个血条百分点 | 打不中，先查距离与硬直，别加数据量 |
| 6 | 有伤害局比 | 局内 D>0 的局 / 总局 | ≥ 0.75 | 命中可复现 | 命中是碰运气 |
| 7 | `A`/局 | A / 局数 | ≥ 3 | 起手够密 | 专家不敢出手（skill_gate/band 设太紧） |

**C2（课程 ②）= C1 全部 + 下面两条**

| # | 判据 | 算法 | 阈值 | 含义 |
|---|---|---|---|---|
| 8 | `hp_s` 末值最小值 | `min(局末 hp_s)` | **≥ 0.60** | 每局结束时还活着；低于它就是被木桩压着打，节奏不可持续 |
| 9 | 死亡局数 | `#{末行 hp_s <= 0.001}` | **== 0** | 一局都不许死（1119b 是 1 死 + 1 残血） |

**每局拍数**

| 判据 | 阈值 | 含义 |
|---|---|---|
| 拍/局 == `--run` | 差 ≤ 2 拍 | 跑满计划；1119b 是 60/48（计划 80）→ 提前死/中断 |
| 有效拍/局 = `#{loc.dist != null}` | ≥ 0.5 × 拍/局 | 课程设计是否真的把「能打的拍」提到了前台 |

### 3.4 一键复算

```
python .tmp\judge_1119e.py .cap\teach-1119-203413-smoke_1119c_noatk.jsonl --course 1
python .tmp\judge_1119e.py .cap\teach-1119-203015-smoke_1119b.jsonl       --course 2
```
（`.tmp/judge_1119e.py` 是本轮新写：只读 jsonl、不碰设备、按上表逐条打 PASS/FAIL。）

实跑结果（可复现）：

| 批 | 课程 | dist_ok | pos_ok | box | still | A | DPA | 有伤害局 | hp_s 末 | 结论 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1119c（敌攻关） | 1 | **27.5% FAIL** | 96.9% PASS | **5 FAIL** | **85.6% FAIL** | 8 | 0.0762 PASS | 1.00 PASS | 1.0000 | 命中质量达标，**采集有效率不合格** |
| 1119b（敌攻开） | 2 | 100% PASS | 100% PASS | 0 PASS | 44.4% PASS | 14 | **0.0000 FAIL** | **0.00 FAIL** | **0.0000 FAIL** | 坐标合格，**战斗结果全灭** |

---

## 4. C. 为什么不再做 h51e_on（敌人攻击=开 + 现有策略）

数字全部来自 `.cap/teach-1119-203015-smoke_1119b.jsonl`（108 行，ep0=60、ep1=48，计划 80/局）：

1. **0 命中 0 伤害**：攻击帧 14（`attack` 8 + `skill1` 2 + `c3a` 2 + `ult_a` 1 + `c1c2` 1），`hit` 帧 **0**，`Σdmg = 0.0000`，`hp_o` 两局恒 **1.0000**（一点没打到）。
2. **不是距离问题**：14 个攻击帧里 **5 帧距离 ≤ 1.11**（ep0 t=22 dist 0.50；ep1 t=16 0.91 / t=20 0.80 / t=22 0.90 / t=24 0.72）**依然 0 伤害**。对照 1119c：dist<0.9 的 7 帧 **7 帧命中**（合计 0.5401 伤害）、0.9~1.6 的 1 帧命中。→ 同样的距离，敌攻关时必中、敌攻开时必空 → 是**出招被受击硬直/替身吃掉**，不是够不着。
3. **这 5 帧贴脸空挥时的血量**：hp_s 已经从 0.26 掉到 0.04（ep1 t=16→t=24），`why` 全是 `hold_cast`/`main_cast`/`recover_cast`（硬直与恢复分支）。
4. **我方被打死**：hp_s ep0 0.3832→0.0973、ep1 0.5818→**0.0000**；ep1 t=47 那帧 `aname=attack, hp_s=0.0000`——死在出招动作里。
5. **跑不满拍**：60 + 48 = 108 拍，计划 160 拍，**损失 32.5% 的机器时间**；且 ep0 起始 hp_s 只有 0.3832（残血带进下一局），越跑越差。
6. **而且这批不是「BC 退化」造成的**：`bc_src` 全 `"exp"`（§1.1）。所以「换掉 BC 就能救」这个假设在这批数据上**没有证据**；反过来，`bc_act` 与专家一致率从 1119c 的 84.4%（135/160）掉到 1119b 的 **32.4%（35/108）**、`bc_p` 均值 0.943→0.593 —— 说明敌攻开时**观测分布整体漂移**，此刻让 BC 接管只会更糟。

> 一句话：**敌攻关时专家 8 发 8 中；敌攻开时专家 14 发 0 中且被打死。**在「出招被吞」和「每局回血」这两件事没解决之前，敌人攻击全开只产废数据。

---

## 5. D. 风险与止损

**立即停采（kill switch）——满足任意一条就停，不要「再跑两局看看」：**

| # | 条件 | 观测方式 | 为什么必须停 |
|---|---|---|---|
| 1 | **单局出现任意 `pos_why=="box"`** | `judge_1119e.py` 的 box 列 | §1.3：box 之后整局对手坐标消失，该局剩下的拍全是 still，继续跑只是烧时间 |
| 2 | **`dist_ok` < 95%（整批或单局）** | 同上 | 采集有效率崩了，产出的 obs 有一半标签是「坐标缺失 → still」，会把 BC 教成站桩 |
| 3 | **连续 2 局 `hits == 0`** | `judge` 的 hit 列 | 命中链断了（侧别/血表/距离），继续采只会把「打不中」写进数据集 |
| 4 | **`still` > 70%** | 同上 | 1119c 就是这个数，说明又在空转 |
| 5 | **任一局末 `hp_s` ≤ 0.001（死亡）** | 课程 ②/③ 专用 | 局被提前截断，样本长度不齐；先解决回血 |
| 6 | **`bc_act` 与 `aname` 一致率 < 60%** | `.tmp/_bc_vs_aname.py` | 影子都对不上，说明观测漂移，此时接管 BC 必崩 |

**次级风险（不立刻停，但要记录）：**

- `hp_sanity` 每局开头会临时改 `SW_ENEMY_ATK`/`SW_NO_REGEN`（`runtime/hp_sanity.py:312-341`），每局前约 3 秒的「敌攻状态」不可信；`hp` 侧别自检在两批里都是 `★失败: 无法判定`（`.cap/smoke_1119c.log`、`.cap/smoke_1119b.log`）——**侧别目前是靠 `hp_s` 恒定 / `hp_o` 单调下降这两条旁证**，一旦 `hp_s` 也开始动，必须先停。
- 课程 ① 若 `--fix-start` 反而让召唤贴墙（`runtime/autoplay.py:3650-3657` 记的历史坑），box 会更频繁 → 第一局就查 box 列决定要不要去掉它。
- `--bands 0.6,1.0` 比 1119c 更近，有可能让专家「进不去 band 就一直走」→ 若 `still` 掉下来但 `A`/局 也掉到 3 以下，退回 `1.0,1.5`。

---

## 6. E. 给 lead 的执行清单（5 条，按顺序，一条一命令）

> 全部在 `<PROJECT_ROOT>` 下执行。设备归你，我只给命令。

**1）先把正在跑的 h51f（20 局）跑完，然后立刻验尸**（这批用的还是 `--run 80` + `bands 1.0,1.5`，按 §1.3 大概率一半以上的拍是 `dist=null`）：
```
python .tmp\judge_1119e.py .cap\teach-1119-203818-h51f_noatk.jsonl --course 1
```
看两件事：`dist_ok` 是否 ≥95%、`box` 是否 >0。**任一不合格 → 这批数据只留作「坐标丢失」的证据，不进训练集。**

**2）跑课程 ①（推荐方案，6 局 × 40 拍 ≈ 40 秒）**：
```
python runtime\autoplay.py --run 40 --hz 10 --tag c1_hit --episodes 6 --real-cd --skill-gate --atk-cd 0.4 --bands 0.6,1.0 --band-hold 20 --fix-start --bc-ckpt ckpt\_h13c70_s0.pt --bc-ckpt-alt ckpt\_h13c79_s0.pt
```

**3）判 ①（`<hhmmss>` 换成实际文件名里的时间戳）**：
```
python .tmp\judge_1119e.py .cap\teach-1119-<hhmmss>-c1_hit.jsonl --course 1
```
C1 七条全 PASS 才算过；只要 `box>0` 或 `dist_ok<95%` 就**别往下走**，回到坐标问题。

**4）① 过了才跑课程 ②（敌攻开 + 短局，验「被反击时还能不能打中」）**：
```
python runtime\autoplay.py --run 40 --hz 10 --tag c2_press --episodes 6 --real-cd --enemy-atk --skill-gate --atk-cd 0.4 --bands 0.6,1.0 --band-hold 20 --fix-start --bc-ckpt ckpt\_h13c70_s0.pt --bc-ckpt-alt ckpt\_h13c79_s0.pt
```
判：`python .tmp\judge_1119e.py .cap\teach-1119-<hhmmss>-c2_press.jsonl --course 2`。**先看第 8/9 条（`hp_s` 末值 ≥0.60、死亡局 == 0）**——不过关说明「短局 + 复位回血」撑不住，课程 ② 也别做了，回到 ① 加长。

**5）任何时候看到下面任一信号，立刻停采**（照 §5 表执行，不用问我）：
```
python .tmp\judge_1119e.py .cap\<最新批>.jsonl --course 1
```
`box>0` / `dist_ok<95%` / 连续 2 局 `hits=0` / `still>70%` / 有局 `hp_s` 归零。

---

## 7. 附录：本轮所有数字的复算方式

| 脚本 | 作用 |
|---|---|
| `.tmp/_probe_cap.py` | 打印 `.cap` 首行/第 40 行的全部字段名与样例值（确认 33 键） |
| `.tmp/_stats_cap.py` | 每批 rows/局数/攻击帧/hit/Σdmg/局内 hp 轨迹/still/pos_ok/aname/why/attack 距离分布 |
| `.tmp/_stats2.py` | `bc_act` 分布、hit 行明细、attack 行明细、`pos_ok=false` 明细 |
| `.tmp/_stats3.py` | 距离分桶（<0.9 / 0.9-1.6 / >1.6）的攻击帧数、命中帧数、伤害 |
| `.tmp/_stats4.py` | `loc.dist=null` 比例、`why=pos_wait` 与 null 的重合、每局丢失拍数、可用性序列 |
| `.tmp/_stats5.py` | 每局「首次 dist=null 的 t」与「pos_ok=False 的 t」的时序对照（§1.3 的表） |
| `.tmp/_stats6.py` | 1119b 全部 14 个攻击帧明细（距离/血量/why/`bc_act`，§4 的证据） |
| `.tmp/_bc_vs_aname.py` | `bc_src`/`bc_arm` 分布、`bc_act` 与 `aname` 一致率、`bc_p`/`bc_top` 统计（§1.1、§4 第 6 点） |
| `.tmp/judge_1119e.py` | **判据复算器**：按课程 1/2/3 的阈值逐条 PASS/FAIL（§3.4） |

原始日志（复原启动参数的唯一来源，UTF-16LE，`read` 会报 binary，用 python/TextDecoder 解）：
`.cap/smoke_1119c.log`、`.cap/smoke_1119b.log`、`.cap/run_h51f_noatk.log`。
