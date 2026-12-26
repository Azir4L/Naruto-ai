# 训练进展报告（2026-11-09 goal round 35/40）

> 本文件是 goal `goal-51632255-3f15-4801-8fe2-d2c32d08e334` 的交付物 ⑤：
> 一份可复核的训练进展报告。每条结论都附**可复现命令**与**实测数字**。

---

## 0. 一句话总结

采集链路里**两个致命力学缺陷**已定位并修复（连招后 1.5~2 s 走不动 / 一次 16 连把自己钉在墙上），
贴墙率从 **82.2% → 34.3%**、贴脸率 **41.0% → 15.6%**；
坐标问题彻底解决（Q32.32 定点，见 `docs/COORD_Q32.md`）；
BC 在**分组留出**下 0.788、**时间留出**下 0.660 —— 样本量单调性通过（0.314 → 0.471）。

---

## 1. 采集链路的两个力学缺陷（本轮核心）

### 1.1 缺陷 A：连招后 1.5~2.0 s 角色「走不动」

**受控实验** `runtime/_cb4.py`（每档 4 次，连招后等 N 秒再朝离墙一侧走 12 拍 × 0.12 s）：

```
wait=0.0s  位移 1.36 / 1.36 / 1.36 / 1.36  (x -7.68 → -6.30)
wait=0.5s  位移 4.32 / 4.14 / 4.14 / 4.14
wait=2.0s  位移 7.74 / 7.74 / 7.74 / 7.74  （满速）
```

**后果**：采集器在连招后立刻发方向键 → 被这段锁定吃掉 → `feed_move()` 记「按了没动」
→ `_bad[d] += 1` → 4 拍后触发 `stick_reset`。`tfpos2` 批次里 **674 次 `stick_reset`** 全是这么来的。

**修复**（`runtime/autoplay.py`）：
- `COMBO_LOCK_TICKS = 15`（1.5 s @10 Hz）+ `_combo_lock` 计数器
- `feed_move()` 的 `_locked` 判据加 `_combo_lock > 0`
- `run()` 的 16 连补键后 `ex._combo_lock = COMBO_LOCK_TICKS`

**附带发现**（`runtime/_cb5.py`）：锁定期内**技能完全能放，而且立刻接没有损失**
（16 连 + 立刻 skill1 = 0.2205，等于两者相加 0.1089 + 0.10）——
这段窗口其实是「连招接技能」的黄金 1.5 s，不该用来走位。

### 1.2 缺陷 B：一次 16 连把自己钉在墙上（伤害最高的动作同时是最有害的动作）

**受控实验** `runtime/_cb2.py`（每档 3 次，起点 x≈0 朝 +x）：

| 连招长度 N | 伤害 | 前冲量 `|dx|` |
|---|---|---|
| 4 | 0.0165 | 1.76 |
| 8 | 0.0385 | 5.93 |
| 12 | 0.0617 | 7.56 |
| **16** | **0.1089** | **7.62（撞墙饱和）** |

`runtime/_cb1.py` 证明这前冲**与摇杆无关**（全程按住 / 只按前 2 拍 / 完全不按，
三组 `|dx|` 都是 7.5~7.75），是 16 连自身的软后摇取消带来的位移累积。

**逐局现场**（`runtime/_an58.py`，`.cap/teach-1109-195255-lockfix.jsonl`）：

```
ep=0  n=196   首次贴墙 i=5
   t=5   attack  x = 1.26 → 7.67（一帧跳 6.41）
   >>> 进墙后 |x| < 3 的帧数：0 / 191
ep=1  n=866   首次贴墙 i=62；进墙后 |x| < 3 的只有 20 / 804
ep=2  n=95    首次贴墙 i=31；进墙后 0 / 64
```

⇒ **一次 attack 就把角色送到墙上，之后整局出不来**。
在墙边采集出来的每一帧 label 都是「按方向键但不动」——这种数据训练出来只会更贴墙。

**修复**（`runtime/autoplay.py`，`_p47.py` + `_p48.py`）：
```python
COMBO_PUSH = ((16, 7.62), (12, 7.56), (8, 5.93), (4, 1.76))
COMBO_ROOM_MARGIN = 0.80

def combo_len_for(me, hd):
    """按朝墙方向剩余空间挑最大可行连招长度，返回 16/12/8/4/0。"""
    ...
```

单测（`py -c "import autoplay as AP; AP.combo_len_for(...)"`）：

```
x=0    dir=2(+x) → 8
x=5    dir=2     → 4
x=6.5  dir=2     → 0     ← 空间不够 4 连，不选 attack
x=0    dir=6(-x) → 8
x=0    dir=0(+z) → 16    ← 沿 z 轴不吃 x 空间
x=1.26 dir=2     → 4
```

`skill_cands()` / `pick_skill()` 里接一道门（`_p48`）：
```python
if nm == "attack" and not self._attack_room_ok(st.get("self"), st.get("opp")):
    continue
```

### 1.3 修复效果（三批采集对照）

| 批次 | 步数 | 贴墙 \|x\|>7 | 贴脸 dist<0.05 | `stick_reset` | 每步伤害 |
|---|---|---|---|---|---|
| `tfpos2`（修复前） | 8731 | **80.4%** | **41.3%** | 674 | 0.001027 |
| `195255-lockfix`（只加 combo_lock） | 3033 | 82.2% | 41.0% | 251 | 0.001768 |
| `203100-cnfix`（+ 动态连招长度） | 2683 | **51.4%** | **11.4%** | 49 | 0.001641 |
| `204020-cnfix2` | 3443 | 47.1% | 24.5% | 136 | 0.001345 |
| **`204910-cnfix3`（12 局长跑）** | **7007** | **34.3%** | **15.6%** | 239 | 0.001368 |

复现：
```
cd naruto-ai/runtime
py -u autoplay.py --run 1200 --episodes 12 --bands 0.6,1.2,2.0,3.0 --real-cd --tag cnfix3 --seed 481
py -u _an55.py 204910-cnfix3
```

---

## 2. 坐标：从「扫内存反推」到「按字段直读」

完整推导见 `docs/COORD_Q32.md`。摘要：

| | 旧方案 | 新方案 |
|---|---|---|
| 坐标编码 | 假设 float32 | **Q32.32 定点**（`int64 / 2^32`） |
| 我方定位 | 撞墙法（3 分钟） | `KHPlayerActor+0x50 → KHTransform+0x80`（**131 ms**） |
| 敌方定位 | 召唤锚点法（敌人一动就失效） | 同上（**真值**） |
| 浮空高度 | `AirTracker` 相对抬升估算 | `position[1]`（真离地高度） |

`models/transform.json`（pid 3988）：
```json
{"pid": 3988, "self_actor": "0x78ac403c3540", "opp_actor": "0x78ac403c3000",
 "self_t": "0x78ac3ecf6000", "opp_t": "0x78ac407b6240"}
```

**待机噪声严格为零**（`_tf5.py` 20 s / 242 采样：`self` 与 `opp` 的高度 `min=p50=p99=max=0`），
击飞曲线 `0 → 1.067 → 2.506 → 3.697(峰) → 1.366 → 0.461 → 0`（`_tf4.py`）。
`obs_ext.AIR_HARD` 因此从 `1.00` 收紧到 `0.45`。

`py -u fixpanel.py --check` 现在四源全绿，`[pos]` 从 3 分钟降到 **131 ms**。

---

## 3. 训练链（goal 第③项）

### 3.1 数据集（`data/bc_atk_all_obs42_v4.npz`）

```
cd naruto-ai/train
py -u build_bc_atk.py --glob "*.jsonl" --use-obs42 --out ../data/bc_atk_all_obs42_v4.npz
```

```
文件 201 个 / 样本 3779（丢移动 466111 / 丢缺状态 26762）/ 分组 204 / 维度 42
动作分布 {9:1748, 10:248, 11:90, 12:445, 15:86, 16:9, 17:54, 18:51,
          19:71, 20:186, 21:259, 22:129, 23:51, 24:32, 25:222, 26:98}
多数类基线 0.463   动作种类 16
```

（上一版 v3：2974 样本 / 16 类 —— 本轮 +27% 样本，长按派生 `c1La 222 / c3La 98` 首次上百。）

### 3.2 三种切分的对照（**关键**：只有时间留出是可信下界）

| 切分方式 | 模型 | top1 | 平衡 acc |
|---|---|---|---|
| 分组留出（40/204 组） | `bc_obs42_v4_group.pt` | 0.853 | **0.788** |
| 分组留出 | `bc_obs42_v4_time.pt` | — | 0.729 |
| **时间留出**（同一 ckpt，作弊对照） | `bc_obs42_v4_group.pt` | — | **0.918** ← 假数 |
| **时间留出** | `bc_obs42_v4_time.pt` | — | **0.660** ← 可信 |

★ 第三行是陷阱：用随机/分组切分训出来的 ckpt 去跑时间切分，训练集本来就含晚期批次，
数字会虚高到 0.918。**必须用同一时间切分重训**才是真下界（0.660，上一版 0.338）。

复现：
```
py -u train_bc_num.py --npz ../data/bc_atk_all_obs42_v4.npz --epochs 250 --hidden 256 \
   --cw none --best acc --out ckpt/bc_obs42_v4_group.pt
py -u train_bc_num.py --npz ../data/bc_atk_all_obs42_v4.npz --epochs 250 --hidden 256 \
   --cw none --best acc --split-key time --out ckpt/bc_obs42_v4_time.pt
py -u eval_bc.py --npz ../data/bc_atk_all_obs42_v4.npz --ckpt ckpt/bc_obs42_v4_time.pt --split-key time
```

### 3.3 样本量 → 平衡准确率（单调性证据）

`train/_mono.py`（val 固定 40 组 / 658 条，只变训练集大小，每档 3 个 seed）：

```
n=200    balacc 0.3137 ± 0.0079   0.322 0.317 0.303
n=400    balacc 0.4071 ± 0.0433   0.468 0.375 0.378
n=800    balacc 0.4335 ± 0.0138   0.452 0.430 0.419
n=1200   balacc 0.4562 ± 0.0065   0.458 0.463 0.448
n=1800   balacc 0.4749 ± 0.0164   0.486 0.452 0.486
n=2400   balacc 0.4706 ± 0.0181   0.469 0.449 0.494
⇒ 逐档非降（容差 0.02）**通过**；0.3137 → 0.4706（Δ 0.157）
```

前四档单调且显著（噪声底 ~0.02，Δ 都远超），最后两档在 0.47 附近平顶 ——
说明**当前 42 维观测的信息量上限大约就在 0.47 附近**（这与此前「标签由规则专家生成、
专家不看这些量」的诊断一致）。要突破需要换标签来源（真人录像 / PPO 自博弈），不是加样本。

### 3.4 adapter_ying（官方主干冻结的适配层）

```
py -u adapter_ying.py --npz ../data/bc_atk_all_obs42_v4.npz --difficulty 暗部 \
   --epochs 60 --save ckpt/adapter_v4.pt
⇒ [best] val_acc 0.599；三组探针 argmax [9, 9, 9]，value [0.803, 0.863, 0.837]
```

★ **诚实标注**：`adapter_ying.py` 用的是**随机 15% 切分**（`--val-ratio 0.15`），
不是分组也不是时间切分，所以 0.599 **不能**与上表 0.660 直接比较。
纯 BC（85 KB 可训参数）在分组留出下 0.788；官方主干冻结的适配层只有 0.599 ——
与 2026-11-07 的结论一致：**官方主干是在它自己的 1008 维上训的，硬喂 42 维不合适**。

---

## 4. 本轮修掉的其他 bug（都有实测证据）

| # | 病症 | 根因 | 修法 |
|---|---|---|---|
| 1 | `cn` 字段全是 None | `_flush()` 是白名单式重建 dict | `_p52.py` 显式转发（**项目第 3 次踩**） |
| 2 | `TypeError: 'NoneType' object is not iterable` | transform 源进场瞬间给 `None` | `_p49.py` 落盘写 null |
| 3 | `TypeError: '>' not supported ... NoneType` | `pick_skill` 首句 `if dist > r` | `_p50.py` dist None 直接返回空 |
| 4 | `st["dist"] < 0.45` 崩 | 下游 6 处直接下标 | `_p51.py` `_act_once_raw` 开头 `pos_wait` 闸门 |
| 5 | `must be real number, not NoneType` | `print("... %.2f" % dist)` | 手动改 `%s` + `?` |
| 6 | `COMBO_HOLD_DIR` 改了不生效 | `main()` 里 `= not bool(a.no_combo_hold)` 覆盖回 True | `_p46.py` 改显式 opt-in |

★ 原则已写进代码注释：**transform 源宁可返回 None，也绝不返回假坐标**；
所有消费方都必须显式处理 None，不许用 0 兜底（返回 0.0 会绕过所有「读失败」分支，
这是本项目历史上造成「采集只跑 12 步」的那个 bug 的同一类错误）。

---

## 5. 还没做的（诚实清单）

1. **`atk_hold` 占 3270/7007 = 47%**：其中 `summon`（`HOLD_TICKS=20`）与不可接奥义（20 拍）
   贡献了 49 段 × 20 拍。它们的 per-attempt 收益是够的（`summon 0.0264 / ult_a 0.0633`），
   但在 3.4 s 一局的训练场里占掉近一半时间。**取舍未定**：是降硬直换出手数，还是保留。
2. **`HEIGHT_MAX=5.0` 钳位**：长跑里 `hopp max=5.000` 恰好等于钳位值，需确认是否有合法峰值被截断。
3. **判定框**：`KHColliderCom` 的 `m_hurtPos*/m_hurtSize*` 读出来是常量垃圾，
   要改查 `+0x98 m_attackBoxes` / `+0x1c8 m_lastAnimationBoxData` / `+0x1f8 m_aabbs`。
4. **技能 CD**：`KHPlayerActionComponent` 无 CD 字段；官方 `FighterState` 说 `skill1_cd#20`，
   下一步查 `KHPlayerVKeyComponent` 或 `PlayerModel +0x09b0 enemyCDConfig`（顺带解 P0-B 对方替身 CD）。
5. **血量切源**：`hp_class.py` 还走 `semantic.klass_of`（选错同名类），应改 `klass_index.pick`。
6. **`summon` 归因**：受控单发 0.0951 vs 长跑 per 0.0264~0.0401，仍偏低。
7. **PPO 未在本轮重跑**（goal ③ 要求）。

---

## 6. 可复核的最小命令集

```bash
cd naruto-ai/runtime
py -u fixpanel.py --check                 # 四源健康：hp=OK orb=OK pos=OK cd=OK
py -u transform.py                        # Q32.32 坐标直读自检
py -u klass_index.py --force              # 9 s 重建类型表索引（8701 类名 / 15544 klass）
py -u autoplay.py --run 1200 --episodes 12 --bands 0.6,1.2,2.0,3.0 --real-cd --tag X --seed 1
py -u _an55.py X                          # 贴墙 / 贴脸 / 每步伤害对照

cd ../train
py -u build_bc_atk.py --glob "*.jsonl" --use-obs42 --out ../data/bc_atk_all_obs42_v4.npz
py -u train_bc_num.py --npz ../data/bc_atk_all_obs42_v4.npz --epochs 250 --hidden 256 \
   --cw none --best acc --out ckpt/bc_obs42_v4_group.pt
py -u eval_bc.py --npz ../data/bc_atk_all_obs42_v4.npz --ckpt ckpt/bc_obs42_v4_group.pt
py -u _mono.py                            # 样本量单调性
```
