# 火影 AI 训练 — 交接笔记（2026-11-11 夜，暂停点）

明天从这里继续。工作目录 `<PROJECT_ROOT>`。

## 一、今天做完了什么

### 1. 坐标链路彻底修好（这是卡了整整两天的最大阻塞）
三个独立 bug 叠加，都记在 `docs/COORD_Q32.md` 的「## 八之四」：
1. `mem_dd.alive()` 拿 `int == str` 比较，恒为 False → 制造了「一扫描就把游戏搞崩」的假象。
2. `adb shell` 的 PTY 把 `\n` 改成 `\r\n`（读 16384 字节得 16531 字节）→ 对象头读出来左移 8 位，`head == klass` 永远不成立。必须用 `adb exec-out`。
3. `+0x368 AI_Active` 被丢掉 → self/opp 只能靠「谁在动」猜，而训练场「改变敌人位置」会把对手瞬移到我方身上，两者坐标完全重合，看起来像同一份拷贝。

现在定位 self/opp 用的是 `transform.tf_by_ai()`：`nrtclass --class KHPlayerActor` 拿 260 个 actor（安全，1~2 s），逐个校验 `+0x050` 的对象头 == KHTransform klass，再用 `+0x368`（1=对手、0=我方）分辨。实测只有 2 个 actor 的 `+0x050` 真指向 KHTransform，其余 255 个是 0 或别的类。

另外 `transform.py` 顶部缺 `import re` / `import subprocess`，`_nrt_objs` 抛 `NameError` 被 `except` 吞掉，导致新函数「加了但完全没生效」——已补。

验证：`pos_live.read()` 连续跟走位，self 从 -6.30 → 3.42 → -5.04，opp 稳定，dist 1.44 / 11.33 / 2.70 真实变化，`pos_ok=True`。

### 2. obs70 接进了线上（BC 网络终于能对局）
新增 `runtime/bc_actor.py`（`HistState` 维护 hist28、`BCActor` 载 ckpt、`build_obs70` 拼接）。`autoplay.py` 加 `--bc-ckpt` 参数，**只并行记录 `bc_act`/`bc_p`/`bc_top` 三列，不接管动作**（规则专家仍是 teacher）。自检：prev_act 一致 99.98%、网络 top1 一致 97.67%。

首次健康采集 `teach-1111-233139-cfix3.jsonl`（760 行）：命中 23、伤害 1.5662、未归因 0.0000、三列 760/760 全落盘、专家出招 49 拍里 BC 同选 25 拍 = 51.0%。

### 3. BC 主线：三个结构性方向全部否证
- 多任务辅助头（8 族）：λ=0/0.3/0.7 全部不显著。
- `rewards>0` 样本加权：pos2/pos3 不显著，`lin` 连续加权**显著变差**，invcls 只摊平预测。
- 两级级联（先族后细分）：第一版有标签泄漏（Δ 虚高 +0.18），修正后 dim70 Δ−0.0227、dim42 Δ−0.0568，**显著变差**。
- 粗编码历史 `--hist-coarse`：修掉跨文件行号 bug（gap 出现 −10.9 负值）后 5 折种子 Δ+0.0284±0.0163，不显著（σ 比 obs70 大一个数量级），保留在代码里但**不作默认**。

**唯一稳赢的改动仍是 obs70 的 prev_act：配对 Δ +0.0316±0.0034（2σ 0.0069）。**
规律：在 4579 样本 / 257 组的规模上，「增加需要同时学好的东西」都不赢，「减少需要学的东西」才赢。

文档 `docs/BC_SCORE_FORENSICS.md` 已写到 653 行 / 13 章（第十、十一、十二节是今天加的）。

## 二、明天的第一件事

刚启动的 6 局长采集（`--tag coordfix`）因为玩家面板截图超时（`screencap` 20 s 超时）在第 1 局就卡住了，已 kill，产物是空文件（已删）。**没有丢数据，也不需要回滚。**

重启命令：

```powershell
cd '<PROJECT_ROOT>\runtime'
py -u autoplay.py --run 700 --tag coordfix --episodes 6 --hz 10 --ninja sasuke --bc-ckpt ../ckpt/_v9h_s0.pt
```

跑前先确认三件事：
1. `adb shell "pidof com.tencent.KiHan"` = **1912**（不是就得重新标定）。
2. `py transform.py --cal` 应给出 `probe='actor+0x050+ai(1=opp)'`、`n_cand=2`。
3. `py htable.py --show` 应返回双满 `(1.0, 1.0, ...)`；不是就跑 `py htable.py --probe` 重建。

## 三、之后的主线候选（按优先级）

1. **扩数据量**：坐标已通，可以大批量采。注意 `--ninja` 必须显式给（`detect()` 已改成只信 `models/transform.json` 的 `ninja` 字段，宁可不猜）。
2. **找「能直接告诉模型的量」**：目前唯一成功的方向（prev_act）。线索：`ckpt/hit_auc.json` 记录 obs34 对「这一招会不会命中」的 AUC 0.6185（动作 one-hot 基线 0.5584），说明 obs 里确实有命中信息没被显式喂进去。
3. 标签折叠（27→6 类，池化 Δ+0.1075）是最大收益但损失细节，可考虑只作为 top1 场景的备选。

## 四、别浪费时间的地方

- 坐标内存挖掘不要再新开判据：`KHTransform` 全类差分、全 rw 段 float32/Q32.32 三快照差分、`xform_scan` 的 quat/scale 判据，全部已证伪。**唯一有效的是 `actor+0x050+AI_Active`。**
- 「全忍者通用显示对手 CD」（人间道被动）已彻底放弃：`ViewEnemyCDArg` 的 7 位与渲染无因果，`SkillModel` 体内无 CD 字段，整窗差分 0 命中。官方机制已查证并写进 `docs/BILI_TUTORIALS.md` §8。
- 佩恩 profile（`runtime/ninja_profile.py`）已落地但实测出招率只有 1.5~1.9%，且当前场上已换回佐助，暂不推进。