# ACCEPTANCE_1119E — 独立验收（针对 20:30 / 20:34 两跑及 5 条主张）

验收人：verifier（独立复核；全程未接设备、未跑采集、未改 runtime/）
仓库：<PROJECT_ROOT>（非 git 仓库，无版本对照）
复算脚本（我自己写，都在 .tmp/）：acc_1119e_recount.py（逐文件统计行数/命中/伤害/hp/pos_ok/aname/bc_act）、acc_1119e_pos_audit.py（用记录的 loc.self/opp 反算 dist 公式与离地高度）、acc_1119e_why.py（why × loc.opp 是否 None × aname 交叉表）
复算环境：Python 3.11.9 / Windows；数据只读，未写回任何 .cap 或 models 文件。

## 一句话结论

两条抓取确实跑通了**记录层**，没跑通**控制层**：五条主张里 0 条完全成立、4 条部分成立、1 条不成立。今天改的三个文件语法全部通过（py_compile 无错），但 runtime/autoplay.py:4357 的 None 通路是 P0 崩溃点，且 runtime/autoplay.py:3786-3798 的 anchor 分支写反了，使得坐标三级降级里的第二级（锚点）**实际不存在** —— 这正是 c 跑 116/160 拍没有对手坐标的直接原因。

## 一、五条主张裁决表

| # | 主张 | 裁决 | 关键证据（路径:行号） | 缺口 |
|---|---|---|---|---|
| 1 | 采集链已打通（160 行/2 局/hits=8/伤害 0.6093/pos_ok 155） | **部分成立** | 五个数值我逐个复算全部一致（见第二节表 1）；但 .cap/teach-1119-203413-smoke_1119c_noatk.jsonl 有 **116/160 拍 loc.opp=None（72.5%）**，why='pos_wait' 114 拍，闸门在 runtime/autoplay.py:2639-2641 直接 return 8,'still'；bc_src 160/160 全是 "exp"（runtime/autoplay.py:4104/4193），BC 一帧都没接管；pos_ok 只反映我方（runtime/autoplay.py:1735 透传 runtime/pos_live.py:332 的恒 True） | 记录层通 ≠ 数据可用。72.5% 的拍没有对手位置，这些拍的 obs 与动作都建立在「敌人不存在」的假设上 |
| 2 | 敌人攻击=开时我方 0 命中 | **部分成立** | 三条数值精确成立：hits=0、hp_o 108/108 精确 ==1.0、hp_s min=0.000000（见第二节表 2）；.cap/smoke_1119b.log 的 [prep] 确实是「敌人攻击=开 禁止回复=关」 | n=108 拍、2 局、单次会话，**没有同会话 A/B 对照**；hp_s 首拍就是 0.3832（开局已残血），说明这段不是从满血起跑的干净对照；且 b 跑 108/108 都有对手坐标，无法排除「打不到」是坐标/朝向问题而非被打断 |
| 3 | BC 策略退化（bc_act=8 占 145、aname=still 占 137） | **不成立** | 两个分布值我都复现了（145/160、137/160）；但归因错：137 个 still 里 **114 个（83%）是 why='pos_wait'**，即坐标缺失造成的早退，不是网络选择；145 个 bc_act=8 里有 135 个实际动作也是 still（bc_act===action 135 拍）；bc_src 全 "exp" 证明 BC 从未接管动作（runtime/autoplay.py:4057 注释「只记录，不影响动作」） | 要谈「策略退化」必须先把 pos_wait 这 114 拍剔掉，再看剩余 46 拍里 bc_act 与 action 的关系；当前数据不支持退化结论，只支持「坐标缺失导致策略退化」 |
| 4 | HP 侧别正确（技能探针 b0 掉血） | **部分成立** | models/hp_side.json 确实是 pid=1908/self=0x716bc4529000/opp=0x716bc17502c0，.cap/htable_probe_1119.log 也确实是「0x716bc17502c0 3105960->2769219 / 0x716bc4529000 3105960->3105960」（单向掉血，判据见 runtime/htable.py:139-147） | 见第三节：n=1 无对照窗口、无双向验证、身份键只有 pid（runtime/htable.py:161-169）、快路径不复核 FINGERPRINT（runtime/htable.py:187-194）；且**第二探针 hp_sanity 在 b、c 两跑都判 unknown/矛盾**（附录日志） |
| 5 | 坐标可信（model transform.json 的 self_t/opp_t） | **部分成立** | b 跑 108/108 拍都有对手坐标、dist 中位 1.5000、木桩静止特征正确；但 c 跑 72.5% 读失败，且 c 跑有对手的 44 拍里 opp 的 y 槽在 ±0.9 抖动（hopp=(y−z)/√2 中位 1.025、max 4.255），木桩不该有离地高度 ⇒ y 槽疑似错读（runtime/tf_dd.py:102-123 快通道**不校验 flag**，慢通道才校验 :125） | 「self 与 opp 完全相同」这个读数本身更像真重合（见第三节判据），但快通道不看 flag 就无法从日志把「真重合」和「别名/错槽」分开 |

## 二、A 部分：我亲自复算的数值（与 lead 值并排）

### 表 1 —— .cap/teach-1119-203413-smoke_1119c_noatk.jsonl（248020 字节）

| 项 | lead 主张 | 我复算 | 判定 |
|---|---|---|---|
| 行数 | 160 | 160 行，全部可解析 | 一致 |
| 局数 | 2 | ep0=80 / ep1=80 | 一致 |
| hits | 8 | hit==True 计 8 | 一致 |
| 总伤害 | 约 0.6093 | sum(dmg)=0.609280，单拍 max 0.2137 | 一致 |
| pos_ok | 155/160 | True 计 155，pos_why={'':155,'box':5} | 一致 |

追加复算（lead 没报但决定可用性）：

- loc.opp=None **116/160 = 72.5%**；loc.dist 同步为 None 116 拍；loc.self 无一缺失。
- why 分布：pos_wait 114 / lock_still 12 / hold_cast 6 / combo_lock 5 / turn 7 / main_cast 3 / 其余 13。
- aname：still 137 / attack 6 / move_* 15 / ult_b 1 / ult_c 1。
- bc_act：8→145、2→3、22→3、3→2、5→2、6→2、7→2、4→1；**bc_src 160/160 = "exp"**；bc_arm A 80 / B 80。
- 交叉表：bc_act=8 的 145 拍中 aname=still 135；still 的 137 拍中 why=pos_wait 114；bc_act===action 共 135 拍。
- 分局：ep0 n=80 hits=5 still=62；ep1 n=80 hits=3 still=75（后半局更差）。
- 血量：hp_o 0.529603~0.979753（无一 >1），hp_s 恒 1.000000（160/160）——与「敌人攻击=关」一致。
- dist 公式核对：44 个有三元 loc 的拍，dist 与 sqrt(Δx²+(Δz·√2)²) **44/44 吻合**；用 (Δy+Δz)/√2 式只有 21/44 ⇒ 落盘的 dist 走的是 runtime/pos_live.py:54-64 的 z-only 式，不是 runtime/opp_track.py:122-129 的混合式。两个模块的 dist 语义不一致，见第四节。

### 表 2 —— .cap/teach-1119-203015-smoke_1119b.jsonl（178570 字节）

| 项 | lead 主张 | 我复算 | 判定 |
|---|---|---|---|
| hits | 0 | 0（108 行） | 一致 |
| hp_o | 恒 1.0 | 108/108 精确 ==1.000000 | 一致 |
| hp_s | 掉到 0 | min=0.000000，末值 0.0 | 一致 |

追加复算：

- 行数 108（不是 160）、ep={0:60, 1:48}；loc 三元齐全 108/108；dist min 0.0402 / median 1.5000 / max 4.3470。
- **hp_s 首拍就是 0.3832338471841234**，max 仅 0.581791 ⇒ 这一局不是从满血开始记录的（上一局余血或读数时点问题），把它当「满血→被打死」的对照是错的。
- hp_s 共 15 步下降；t=72 出现 hp_s 0.0973→0.5818 的跳升，是第二局回合重置，不是回血。
- aname：still 48（其中 sub_hold 36）、move_* 41、attack 8、sub 4、其余 7；bc_src 同样全 "exp"。

### 表 3 —— 伤害记账（我一开始怀疑账目不闭合，复算后**自我否证并撤回**）

| 量 | 值 | 说明 |
|---|---|---|
| 全文件 hp_o 逐拍上升总和 | 0.449620 | 全部发生在 ep0→ep1 边界，是木桩回满血 |
| **局内逐拍上升总和** | **0.000000** | 按局内做差分后完全为 0 ⇒ 无回血污染 |
| 局内下降总和 | 0.830884 | = 下面两行之和 |
| 其中 dd ≤ HIT_EPS(0.0015) 的 14 次微降 | 0.006814 | 不计归因 |
| 其中 > EPS 的下降 | 0.824070 | = 日志 0.6093 命中 + 0.2148 未归因 |

结论：0.609280 + 0.214790 = 0.824070，再 + 0.006814 = 0.830884，**逐位闭合**。.cap/smoke_1119c.log 汇总行「命中 8 总伤害 0.6093 未归因 0.2148 血表脏读 0」可信，**伤害记账本身没有脏读、没有回血污染**。我先前根据 0.44962 上升推断「回血开着污染了账目」是错的，此处撤回。

唯一站得住的开关类瑕疵：探针期回读是「敌人攻击=关 禁止回复=关」，说明 runtime/hp_sanity.py:318 的 P.set_switch(SW_NO_REGEN, True) 没落地（:322 的 applied 判据因此为 False）。本次未造成可观测污染（hp_o 局内单调下降）；但若下一轮跑「敌人攻击=开」，回血开着会把 hp_s 的回血算成「没挨打」，受击标签会被抹平。

## 三、B 部分：第 4/5 条的静态证据审查

### 3.1 「HP 侧别正确」的证据链薄弱点

**薄弱点 1 — n=1 单点、无阴性对照窗口。** runtime/htable.py:130-134 是 act.send('act1 10') → sleep(1.1) → 各读一次 +0x18；全过程只采了前后各一个点。没有「不放技能、等 1.5s、再读」的对照，就无法排除 cur 是被别的东西改的（对手回血、对象重建、GC 搬移）。

**薄弱点 2 — 结构差分这一路是废的，等于只剩一路证据。** .cap/htable_probe_1119.log 原文：「[diff] 0x18..0x400 之间不同的偏移 0 个」。runtime/htable.py:81-93 的 diff_fields() 要求两边 FINGERPRINT 全等且 mx==HP_FULL 才收（:47-78），结果两张表在 0x18..0x400 完全同构 ⇒ 探针前**两张表不可区分**，唯一的判别信息就是那一次掉血。

**薄弱点 3 — 技能同时命中双方的风险，脚本自己防住了，但代价是「判出即单侧」。** runtime/htable.py:121-127 先 panel.summon_enemy() 把敌人召到身边（注释 :119-120 自承「以前距离远就落空→两张表都不掉血」）；:139-147 的判据是「nb<a1 and na==a0 → self=b0/opp=b1」，两边都掉就走 :149-151 判「探针未分出」并 return None 不写盘。所以**同时命中不会产生错误结论，只会产生无结论**。这一点反而是该证据的强项，但要写清楚：它给出的是「唯一一张掉血的表」这个事实，不是「技能只打到一个」的证明。

**薄弱点 4 — 身份键只有 pid，而召唤会重建对手对象。** runtime/htable.py:153-157 只写 {pid,self,opp,how,t}；:161-169 load_side() 只比 pid。pid=1908 在两跑里都没变，但对手是木桩、每次 summon_enemy() 都会重建（runtime/autoplay.py:3758 原注释：「★★ 2026-11-14（第四十三章）：召唤会重建对手对象 → 立刻验 hp 侧别。」）⇒ pid 相同 + 地址已失效是可能态，load_side() 会照样认。

**薄弱点 5 — 快路径不复核 FINGERPRINT 与 mx。** runtime/htable.py:172-196 read_pair() 只校验 0<s_max<2e7 与 0<=cur<=max，跳过了 tables() 里的 FINGERPRINT/HP_FULL 全等检查（:47-78）⇒ 陈旧地址可能读出「合理但错」的 ratio，且不会报错。

**薄弱点 6 — 第二探针给出的是反证，不是旁证。** runtime/hp_sanity.py:539 起的 verify() 每局开头被调用（runtime/autoplay.py:3771），b 跑结论是「行为与视觉都说标为 self 的那份在掉 hp …不足以排除我方在挨打，不交换」（:531 判据），c 跑结论是「标为 opp 的地址掉了 0.016639，但两条血条都没动（△左=0.000000/△右=0.004425 均低于 0.0080）」→ :486-489 判 unknown。两次独立实测都没能确认侧别。

**要补什么实验才能定论（不需要改 runtime 之外的判据）**

1. **双向探针**：先按现法（关敌攻、我方放技能）判一次；再在「敌人攻击=开」下让木桩打我们 3 秒、我方不还手，看**哪一张表掉血**。两次结论必须一致（一次是我打它掉 opp，一次是它打我掉 self），否则侧别不成立。这一步同时也验证 claim 2，两件事一起做。
2. **阴性对照窗口**：不按键等 1.5~2.0s，确认两张表 cur 都不动（排除回血/自然衰减），再做探针。
3. **n≥3 重复 + 每次 summon 后重探**：单发一次判出即写盘（runtime/htable.py:153-157）不够；要求 3 次里 ≥3 次同向，且每次先 summon_enemy() 再探（地址会随重建变化）。
4. **身份键升级**：hp_side.json 增写 (指纹, 表 max, 召唤序号)，load_side() 校验这三项而非只比 pid；read_pair() 快路径也复核 mx==3105960。
5. **三方对齐**：把 hp_sanity 的视觉血条差分（runtime/hp_sanity.py:614 起 d_self_b/d_opp_b 与 _bars_safe）与内存 side 在同一拍上对齐打印左/右血条比值，一次就能看出「内存标为 opp 的在掉」是否等于「右边那条在掉」。

### 3.2 「坐标可信」的证据链薄弱点与判据

**薄弱点 1 — 快通道不校验 flag。** runtime/tf_dd.py:87-127：rd 路径（:102-123）只做两条校验（:117 任一分量 |v|>60 → None；:119 三轴全零 → None），**完全不看 flag**；flag 全 1 的校验只在 dd 慢通道 :125。9 槽形态 A B B A 0 B A 0 B（:9-13）如果槽位漂了，快通道会把相邻字段当坐标照样返回。

**薄弱点 2 — 对手的 y 槽有污染。** c 跑有对手的 44 拍里，x 与 z 冻结在 7.749 / -1.4183（木桩贴墙不动，正确），但 y 在 0.9081 / 0.0315 / 0.8363 / -0.5069 之间逐拍抖动；木桩不会跳，地面态 y==z（.cap/smoke_1119c.log 的 [pos] 行 self=(3.873,-1.418,-1.418) 就是这种）。hopp=(y−z)/√2 中位 1.025、max 4.255 ⇒ **opp 的 y 至少部分时候读的不是位置字段**（疑似 ±0x10 错槽或读到动画状态）。注意 b 跑相反：opp hopp 中位 0、self hopp max 4.074 —— 抖动跟着「谁在动」走，更像槽位语义随 actor 类型不同，而非永久偏移。

**薄弱点 3 — pos_ok 是空指标。** runtime/pos_live.py:267-291 里 pos_ok 只由 _in_box(self) 决定，opp 既不过 _addr_ok 也不校验；:312-337 分支②在「本局没有敌方地址」时返回 opp=None **但 pos_ok=True、pos_why=''**（:332 及今天补的 :334-336）。runtime/autoplay.py:1735-1736 原样透传 ⇒ 落盘的 pos_ok=True 完全不代表对手坐标可用。c 跑 116 拍 loc.opp=None 而 pos_ok 全 True，就是这条。

**薄弱点 4 — 地址文件没有 pid 绑定。** runtime/pos_live.py:76-105 load() 全程不比较 pid（models/pos_field.json 里 pid=3935，当前 1908，地址照样装载），:200-209 _bootstrap() 导入即生效。transform.json 有 pid=1908 但 tf_dd.addrs()（runtime/tf_dd.py:152-157）读的时候也不校验 pid。

**薄弱点 5 — 日志无法事后定源。** 落盘白名单（runtime/autoplay.py:4043-4048、:4068）只挑 loc/pos_ok/pos_why/bc_*，**没有 src 也没有 dist_src**；今天给 float 路径补的 src（runtime/pos_live.py:334-336、:398-399）根本没落进 jsonl。⇒ 事后无法逐拍判断某拍坐标来自 dd_sig9、float 还是沿用的上一拍。

**「完全相同」是真相还是地址失效 —— 判据**

判「真重合」需同时满足：
(a) 相同只持续少数拍，之后分开（召唤贴身后被打飞/走位）；
(b) 慢通道 9 槽 flag 全 1（runtime/tf_dd.py:125）；
(c) 与视觉/事件对齐：召唤动作完成的那一拍起开始重合，且重合期间我方 hits 增加；
(d) 双方 y 槽都等于地面值（同高才叫贴脸）。

判「地址失效 / 别名」的迹象：
(a) 长时间冻结同值（.cap/reset_tf_1119.log step3 连读 t0~t4 全为 self=(-0.753,-1.64,-1.64) opp=(4.0,-2.0,-2.0) **一位不动** —— 那是木桩静止的正常态，但如果 self 也一位不动就是可疑）；
(b) 出现 flag≠1、哨兵 -12345、|v|>60、全零；
(c) 木桩出现离地高度（本节薄弱点 2）；
(d) self_t 与 opp_t 差值不是常数偏移（今天是 0x716bce406920 与 0x716bce428da0，差 0x2480 = 9344 字节，间距合理）。

**我的判断**：那次「self 与 opp 完全相同」更可能是**真重合**（召唤贴身后确实叠在一起），因为 .cap/reset_tf_1119.log 同一会话里紧接着 HUD 复位 step2 就变成 opp=(4.0,-2.0,-2.0)、dist=4.7802，说明对手是从身边被复位到出生点，而不是地址换了。但**证据不足以定论**，两条理由：(i) 快通道不看 flag，无法排除读到别名槽；(ii) dist 精确等于 0.0000，而真实重合时三轴浮点读数全等的概率并不高。

补强实验（不用碰设备也能做的先做掉）：
1. 给 runtime/tf_dd.py 快通道加最小校验（或让 pos_live._read_tf 每 N 拍调一次慢通道 slots() 校验 9 槽形态），把「结构是否还对」纳入读数；
2. jsonl 增写 src / dist_src / 9 槽 flag 位图（4 bit 足够），下一批数据就能逐拍定源；
3. 用 pos_live.py 的探针连读 10 次（静置 1 秒），观察 self 与 opp 是否**同步**跳变——同步跳变 = 同一对象/别名；异步 = 两个对象；
4. 若仍要判重合，用「重合期间攻击是否命中」作为行为判据（重合 1~2 拍内 hits 增加 ⇒ 真贴身）。

## 四、C 部分：今天三个文件的回归审查

`python -m py_compile` 结果（Python 3.11.9）：**runtime/autoplay.py、runtime/pos_live.py、runtime/opp_track.py 三个全部通过**，无语法错。mtime：pos_live.py 20:18:28、opp_track.py 20:18:53、autoplay.py 20:23:50。

**审查前提的坏消息**：runtime/ 下只有 addr_live.py.bak / nrt_ring.py.bak / orb_mem.py.bak，**今天改的这三个文件一个 .bak 都没有**，dist/ 里也没有副本 ⇒ 无法做前后 diff（违反仓库约定的「改文件前先复制 .bak」）。以下结论只能靠 mtime + 代码内标注日期的注释推断改动范围。

| 改动 | 位置 | 编译 | 逻辑副作用 | 严重度 |
|---|---|---|---|---|
| read() 的 hp isinstance 守卫 | runtime/autoplay.py:1744-1762 | 通过 | ① 比原来的 KeyError 好（不再崩在 read() 里）；② 但要求 self 与 opp **同时**是 dict，只缺一个就两个都丢，可用的那侧 ratio 也一起丢；③ ratio 键缺失时静默置 None，不打日志；④ **真正的回归在下游**：见下一条 | **P0** |
| （连带）hp 为 None 的下游通路 | runtime/autoplay.py:4345 / 4357 / 4573、:3945 | 通过（运行期才炸） | :4345 `o2 = st2.get("hp_o", prev_o)` 的默认值只在**键缺失**时生效，键存在而值为 None 时 o2=None；:4353-4356 的上跳守卫判了 None，但 :4357 `dd = max(0.0, prev_o - o2)` **没有 None 守卫** → TypeError: unsupported operand type(s) for -: 'float' and 'NoneType'；:4573 `prev_o = o2` 把 None 传染给下一拍；:3945 `prev_o = (info.get('st') or {}).get('hp_opp', 1.0)` 在 reset 时同样拿不到兜底。该段在 :4145 起的主循环体内（缩进 16），:4084-4597 区间内缩进 ≤12 的 try/except 数量为 **0** ⇒ hp 读成「有 dict 但缺 self/opp」时进程必崩 | **P0（必须开跑前修）** |
| 坐标不可用时的显式报错 | runtime/autoplay.py:1646-1655 | 通过 | ① 方向对（原来静默 return None）；② 只挡 NaN 与 |v|>1e4，**挡不住「盒内但错槽」**（本次 opp 的 y 抖动就在盒内）；③ 打印内容含 self/src/pos_ok/why，但**没有 opp 的状态**，half-blind；④ 触发即 return None，等价于这一拍 pos_wait（:2639），若我方地址真坏会 160 拍刷屏 | 中 |
| 写 anchor 前判 src/pos_ok | runtime/autoplay.py:3782-3799 | 通过 | **逻辑写反**：:3787 `if _src0 in ("transform","dd_sig9"): 只 print`；:3793 `elif not pos_ok: 跳过`；:3798 `else: OT.anchor(...)` ⇒ anchor 只在「src 既不是 transform 也不是 dd_sig9 **且** pos_ok=True」时才写，**正常的 dd_sig9 健康路径永远不写 anchor**。注释 :3783-3785 声称「写 anchor 前必须先看 pos_ok」，实现却把 anchor() 放进了健康源的互斥分支。后果：models/opp_anchor.json 至今是 **2026-11-17 13:11:45、pid=28582、坐标 [-12345,-12345,-12345]**，而 runtime/opp_track.py:102-111 valid() 查 pid 不符即失效 ⇒ :1700-1711 的锚点兜底**恒返回 None**，三级降级实际只有两级。与 c 跑 116 拍 loc.opp=None 直接呼应 | **P0** |
| float 路径补 src | runtime/pos_live.py:334-336、:398-399 | 通过 | ① 补了但**没人看得见**：jsonl 落盘白名单（runtime/autoplay.py:4043-4048）不含 src/dist_src；② 分支②（OPP_ADDR==0，根本没有敌方地址）与分支③（真的有 float 地址）都被标成 src='float'，两种完全不同的情形混为一谈；③ 分支②仍返回 pos_ok=True（:332），src 补上也没改变这点 | 中 |
| opp_track anchor 范围守卫 | runtime/opp_track.py:84（拒 -12345±1）、:88（拒 |v|>60）、:74-75 注释溯源 device/nrtread.c:74 v=0x7BADBAD | 通过 | ① 方向正确，毒锚点不会再被写入；② 但 dist() :122-129 用 `dv = ((self_y+self_z)-(q_y+q_z))/√2`，与 runtime/pos_live.py:54-64 的 z-only `dh=(a2-b2)*√2` **不是同一公式**；木桩离地时（c 跑 opp hopp 中位 1.025）锚点距离会被系统性放大，与 autoplay 报的 dist 语义打架；③ valid() 只查 pid+TTL(900s)，不查 src、不查是否同一场比赛 ⇒ 跨局复用陈血锚点在 900s 内仍算有效 | 中 |

**回归审查小结**：三个文件都能编译，改动方向都对（显式报错、毒值守卫、None 容错），但两处实现细节把「防御」变成了新的故障面 —— 一是 hp 的 None 契约没有贯通到 :4357（P0 崩溃），二是 anchor 的分支结构把健康源排除在写入之外（P0 兜底失效）。这两条都不是语法问题，py_compile 查不出来，只能靠读控制流。

## 五、下一轮开跑前必须先补的 3 件事

**1. 把 hp 的 None 契约贯通（修 P0 崩溃）**
runtime/autoplay.py:4357 的 `dd = max(0.0, prev_o - o2)` 必须先判 None（o2 与 prev_o 双向），:3945 的 prev_o 初始化也要给真兜底，:4345 的 `.get("hp_o", prev_o)` 改成显式 `v = st2.get("hp_o"); o2 = prev_o if v is None else v`。不改这条，hp 一次读空就整局崩，而且崩在 4145 之后的主循环里、外层没有 try/except，定位成本比原来的 KeyError 高得多。

**2. 把坐标降级链修成真有第二级，并让 pos_ok 说真话**
(a) runtime/autoplay.py:3786-3798 的分支改成「健康源 **且** pos_ok → 写 anchor」，或干脆宣布锚点法弃用、删掉 :1700-1711 的 OT 兜底（现在它只会返回 None，留着让人误以为有兜底）；(b) runtime/pos_live.py:332 在 opp=None 时不得 pos_ok=True，pos_ok 拆成 self/opp 两个字段；(c) 落盘白名单（runtime/autoplay.py:4043-4048）加 src 与 dist_src，否则今天补的 src 白补。这三条一起改才有意义 —— 单改任何一条，下一批数据仍然无法回答「这拍的坐标是哪来的」。

**3. HP 侧别必须在 summon 之后重探，且做成双向**
models/hp_side.json 现在的依据是 n=1 单发技能（runtime/htable.py:96-158，无阴性对照、无重复、无反向），身份键只有 pid（:161-169），而召唤会重建对手对象；两次独立自检（runtime/hp_sanity.py，b/c 两跑）都判 unknown/矛盾。开跑前要求：每次 summon_enemy() 后重探；n≥3 且带 1.5s 阴性对照窗口；加「敌人攻击=开、我方不还手」的反向一向（哪张表掉血）；read_pair() 快路径补 mx==3105960 校验。这一条同时给 claim 2 提供同会话对照，一举两得。

## 附录 A：.cap 运行日志原文摘录（裁决引用）

.cap/smoke_1119c.log
- [prep] 无尽火力=关（真实 CD） 敌人攻击=关 禁止回复=开
- ⚠ 探测期间未能关掉敌人攻击（开关没切到位（敌人攻击=关 禁止回复=关））—— 文案自相矛盾：括号里回读是「敌人攻击=关」，却报「未能关掉」
- [hp] 侧别自检 ★失败: 无法判定：行为上标为 opp 的地址掉了 0.016639，但两条血条都没动（△左=0.000000/△右=0.004425 均低于 0.0080）
- [hp_sanity] ⚠ 2 下、距离 0.00，对手血条视觉零变化 —— 这不是侧别问题，是命中问题
- [pos] dd_sig9 self=(3.873, -1.418, -1.418) opp=(4.757, -1.418, -1.418) dist=0.8838
- 步数 160  命中 8  总伤害 0.6093  未归因 0.2148  血表脏读 0

.cap/smoke_1119b.log
- [prep] 敌人攻击=开 禁止回复=关
- [hp] 侧别自检 ★失败: 行为与视觉都说「标为 self 的那份在掉 hp」（行为 △self=0.032791，左血条 △=0.035398）…不足以排除「我方在挨打」，不交换
- [pos] dd_sig9 self=(-7.183, 0.934, -1.64) opp=(-6.428, -1.84, -1.84) dist=0.8064
- 步数 108  命中 0  总伤害 0.0000  未归因 0.0000  血表脏读 0

.cap/reset_tf_1119.log（claim 5 的现场）
- step1: [tf] self=0x716bce406900 opp=0x716bce428d80  pos self=[-0.753,-1.64] opp=[-0.753,-1.64] dist=0.0000 flags_ok=True
- step2: [after-reset-tap] self=(-0.753,-1.64,-1.64) opp=(4.0,-2.0,-2.0) dist=4.7802
- step3: 连读 [t0]~[t4] 全为 self=(-0.753,-1.64,-1.64) opp=(4.0,-2.0,-2.0) dist=4.7802

.cap/htable_probe_1119.log
- [table] pid=1908 / 0x716bc17502c0 cur=3105960 (1.000) / 0x716bc4529000 cur=3105960 (1.000)
- [diff] 0x18..0x400 之间不同的偏移 0 个
- [probe] 已召唤敌人贴身 / 放一发技能：0x716bc17502c0 3105960->2769219  0x716bc4529000 3105960->3105960

## 附录 B：models 落盘文件实况

- models/transform.json（401B，2026-11-19 20:27:40）：pid=1908、probe=dd_sig9、self_t=0x716bce406920、opp_t=0x716bce428da0、self_tf=0x716bce406900、opp_tf=0x716bce428d80、self_pos=[-0.753,-1.64]、opp_pos=[4.0,-2.0]、flags_ok=true、how=tf_from_actor(零扫描)。**与主张 5 引用的值一致**。
- models/hp_side.json（121B，20:29:21）：{pid:1908, self:124707669184512, opp:124707621110464, how:"技能探针(b0 掉血)"} = self=0x716bc4529000 / opp=0x716bc17502c0。**与主张 4 引用一致**。
- models/opp_anchor.json（**2026-11-17 13:11:45**）：{pid:28582, pos:[-12345,-12345,-12345], ts:1794892305.65, src:"run-reset"} ⇒ pid 不是 1908、坐标是毒值、两天未更新。

## 附录 C：复算命令

python .tmp/acc_1119e_recount.py    # 两文件逐项统计 + 交叉表 + 血账闭合
python .tmp/acc_1119e_pos_audit.py # dist 公式反算 + hopp=(y−z)/√2 分布 + self/opp 相等拍检索
python .tmp/acc_1119e_why.py       # why × loc.opp is None × aname 交叉表
python -m py_compile runtime/autoplay.py runtime/pos_live.py runtime/opp_track.py

—— 以上所有数字均来自上述脚本对 .cap/*.jsonl 的原文件读取；任一数值可用附录 C 的命令复现。