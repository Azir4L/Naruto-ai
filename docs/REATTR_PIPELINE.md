# 伤害归因修正：从 `LAG_MIN` 到语料口径

2026-11-07。记一次「改对了算法、却把数据表改废」的完整过程。

## 一、问题：平 A 的伤害记到了别人头上

采集器每拍下发一个动作，500 ms 后才真正扣血，所以 `autoplay.py` 用
`LAG_MIN=2` / `LAG_MAX=13`（单位=拍）把掉血归属到窗口内的动作。
这条规则对技能成立，对**平 A 连招**不成立：

`ATTACK_COMBO=16 × ATTACK_GAP=0.20 s` 的第一击由 `env.step()` 在**同一拍**
就打出去，后续 15 击在同一个 for 循环里 sleep 补齐 —— 它的伤害在
`age≈1 拍` 就落地，被 `LAG_MIN=2` 整段挡在门外。

实测后果（1107 全批 1,846 条攻击动作）：`attack` 名义命中率只有 **22.6%**，
且 176 条 attack 里 **124 条（70.5%）** 在后续 22 拍内出现「没被本拍记账的掉血」。

归因延迟直方图（attack）：`1.0拍×43 / 2.0拍×19 / 3.0拍×6 / 6.0拍×10 / 12拍×7`。

## 二、三个被证伪的改法（都在 1,846 条样本上量过）

| 改法 | 总命中 | 副作用 |
|---|---|---|
| 所有招式放宽上限 + 最新者胜 | 44.7% → 48.8% | `skill3` 52.9% → **48.9%**（被 attack 的 34 拍窗口抢走） |
| 所有招式放宽 + 窗口中点打分 | 44.7% → 50.8% | `c1c2` **−20.0** |
| 特异度优先（最窄窗口胜） | 44.7% → 46.0% | `attack` 只 **+2.4** |

## 三、唯一正确的修法：只给 attack 放两个口子

```python
LAG_MIN_OF = {"attack": 1}     # 第一击同拍落地
LAG_MAX_OF = {"attack": 34}    # 16 连 = 32 拍，分批落地
```

实测：`attack` **22.6% → 51.1%（+28.5）**，其余 10 招逐一 **±0.0**
（`skill3` −0.6 / `skill1` −0.4 = 噪声级）。

## 四、单位坑（差点让整个结论作废）

日志里 `t` 是**拍数**（int：0,1,2,…），不是秒。
`reattr.py` 首版把 `t` 当秒用 —— `age < 0.2` 只挡掉 `age=0`、
`age > 34` 几乎永不成立，所有窗口判据全部错位。它当时的输出
「看起来」也是对的（44.9% → 48.8%），纯属巧合。

改成直接按拍比较后，数字才干净：

```
act            n      命中前      命中后       提升
attack       221      22.6%      51.1%     +28.5
skill3       776      52.7%      52.1%      -0.6
skill1       465      43.4%      43.0%      -0.4
其余 8 招                                ±0.0
合计        1846      45.0%      48.0%      +3.0
```

**教训：先确认 `t` 的量纲，再写时间窗口。**

## 五、真正的坑：修了归因，却把 DPS 表改废

修完标签后我做了这一步（错）：

```bash
py runtime/reattr.py --glob "1107-*"            # 生成 8 个 -reattr.jsonl
py runtime/dps_table.py --glob "../.cap/teach-1107-*-reattr.jsonl" --out ../models/dps_table.json
```

那 8 个文件只覆盖 **30,787 行**，占全量语料（72 文件 / 25 万行）的 **12%**。
结果 `models/dps_table.json` 里只剩 6 个招式有数据，`attack` 直接消失。

下一批采集（day9）立刻塌了：

| | day8 | day9（表废后） |
|---|---|---|
| 动作种类 | 9 | **6** |
| `attack` | 85 | **0** |
| `skill2` | 0 | **58**（被虚高的命中率顶上第一） |
| 最长连续 still | — | 35 |

**根因不是归因算法错，是语料口径缩水了 8 倍。**

## 六、正确做法：扫全量语料，在内存里套用归因

`dps_table.py` 已改：默认扫全部 `teach-*.jsonl`（排除 `-reattr` 副本，避免双计），
对每份日志**在内存里**跑一遍 `reattr.reattribute()`，再用修正后的 hit/dmg 建表。

```bash
py runtime/dps_table.py                      # 全量 + 修正归因（默认，正确）
py runtime/dps_table.py --no-reattr          # 全量 + 原标签（建基线对照用）
```

重算结果：**81 文件 / 289,832 行 / 58 个有效格子**，10 个招式全部有数据：

```
skill     n      hitrate  per_attempt
attack   1421     0.55      0.0140
skill3   2544     0.44      0.0400
c3a      2691     0.55      0.0238
scroll   1154     0.36      0.0266
c1a      1694     0.44      0.0130
skill1   1679     0.37      0.0340
```

修复后 day10 前 1,060 拍：9 类动作、攻击密度 8.87%、`attack` 回归。

## 七、另一条独立教训：BC 不读 hit/dmg

排查过程中发现 `train/train_bc_num.py` 与 `train/eval_bc.py`
**只读 `states` / `actions`**（`eval_bc.py` 里 `rewards` 出现 0 次），
`build_bc_atk.py` 写的 `rewards` 来自 `r.get("reward")`，而 `reattr.py`
只改 `hit`/`dmg`/`_attr_lag` —— **`reward` 字段 0 行变化**。

逐位验证：`A_old8.npz` 与 `A_reattr8.npz` 的 `states`/`actions`/`rewards`/
`next_states`/`dones`/`usable` **全部 identical=True**，同种子训练结果
也完全相同（`val_ce 0.7441 / val_acc 0.691`）。

→ 归因修复**对 BC 没有任何影响**，它的收益只体现在两处：
1. `dps_table.rate()` —— `pick_skill()` 的排序依据；
2. 后续 PPO 的奖励（如果改用 `hit` 而非 `reward`）。

## 八、还有一条：训练/评估原来没有随机种子

`train_bc_num.py` 与 `eval_bc.py` 原本都**不设种子**。同一份数据连跑三次：

```
val_acc  0.641 / 0.679 / 0.700
平衡 acc  0.837 / 0.854 / 0.861
```

抖动比任何一次「改动收益」都大 → 所有 A/B 对照都是噪声。
已加 `--seed`（默认 0）+ `torch.manual_seed` + `np.random.seed`，
同种子两次跑完全一致（`0.6860 / 0.735`，丝毫不差）。

## 九、文件清单

| 文件 | 作用 |
|---|---|
| `runtime/autoplay.py` | `LAG_MIN_OF`/`LAG_MAX_OF`/`_lagmin`/`_lagmax`；Bug 28 的 `if`→`elif` |
| `runtime/reattr.py` | 离线重放归因规则，写 `*-reattr.jsonl`；`--dry` 只报告 |
| `runtime/dps_table.py` | `scan(paths, reattr=True)` 内存内套用归因；默认扫全量 |
| `models/dps_table.json` | 81 文件 / 289,832 行重算结果 |
| `models/dps_table.before_reattr.json` | 修正前基线（对照用） |
| `train/train_bc_num.py` | 加 `--seed` |
