# 观测契约（Observation Contract）

> 本文档是第一手记录：2026-11-04 排查「训练链为什么接不上」时逐条验证出来的结论。
> 所有结论都有可复现的实测命令与输出。

## 一句话

项目里同时存在 **三套互不兼容的状态向量**，其中两套都自称「24 维，与 `nrt_env` 完全一致」。
`runtime/obs_contract.py` 是唯一权威，其他所有文件必须以它为准则。

---

## 1. 三套向量与它们的真实关系

| 文件 | 维度 | 数据来源 | 消费者 |
|---|---|---|---|
| `runtime/nrt_env.py` `STATE_KEYS` | **24** | 内存（`pos_live` + `htable` + `orb_mem`） | `train/train_ppo.py` |
| `runtime/nrt_obs.numeric32` | **32 + 图像** | 截图管线 | `train/train_bc.py`、`runtime/agent.py` |
| `train/build_bc.py` `to_state()` | **24（同名不同义）** | `.cap/rollout*.jsonl` | ~~无人消费~~（已补 `train_bc_num.py`） |

`models/bc22.onnx` 实测 IO（`onnxruntime` 读图）：

```
IN  img   ['batch', 3, 90, 160]
IN  num   ['batch', 32]
OUT policy['batch', 22]
OUT value
OUT aux   ['batch', 6]
```

→ 这是 **32 维 + 图像** 那条链的产物，`val_acc 0.914`。改它的输入维度等于作废旧权重，
所以 **24 维是主契约，32 维是派生视图**，方向是 24 → 32，不是反过来。

---

## 2. 发现的四个真 bug（全部实测证据）

### bug 1：`nrt_env` 用了一个已经死掉的坐标源

```
pos_mem  -> {'self': [1.0, 0.0, 0.0], 'opp': [nan, nan, nan], 'dist': nan}
pos_live -> {'self': (-7.7374, -2.0, -2.05), 'opp': (-7.6874, -1.9, -2.0), 'dist': 0.1173}
```

根因：`pos_mem.pos_of()` 假设 **Transform = 四元数(4) + 位置(3)**、`POS_OFF = 0x10`；
实测位置在记录 **+8**、stride **0x18**。且 `models/pos_field.json` 里**没有 `self_t`/`opp_t` 字段**
（只有 `self_cur`/`opp_cur`），`pos_mem.load()` 于是恒 fallback 到硬编码的 pid 21083 时代常量。

**致命放大器**：`_clip01(nan)` 在 Python 里返回 **1.0**（`max(0.0, min(1.0, nan)) == 1.0`，不抛异常）：

```python
>>> max(0.0, min(1.0, float('nan')))
1.0
```

所以坏坐标不会报错，而是静默变成「距离最远、血量满、永远不在射程内」：

```
obs = [1.  0.878 0.122 0.25 1.  0.  1.  0.  ...  1.  1.  1.  1.  1. ...]
                                            v15 v16 v17 v18 v19
pos_ok = True   ← 骗人的
loc.dist = nan
```

### bug 2：两套 BC 链从来没接上

`build_bc.py` 产出 `data/bc.npz`，但**没有任何脚本读它**：

```
$ grep -rn "bc\.npz" --include=*.py .
train/build_bc.py:39:    py build_bc.py --in ../.cap --out ../data/bc.npz   ← 只是注释
train/build_bc.py:229:    ap.add_argument("--out", default="../data/bc.npz")  ← 只是默认值
```

而 `train_bc.py` 要的 `data/demos/*.npz` 里必须有 `frames` 图像 —— 旧视觉路线的产物，
现在状态全走内存，不再录屏。**中间这段是断的。**

### bug 3：示范数据的位置字段是空的

```
file              n    hp_ok  pos_nonzero  dist_mean
human01.npz    4869     0.99      4869       0.00    ← 用户亲自打的 4869 帧，dist 全 0
hunt01.npz      541     1.00       541       0.00
rule02.npz     1120     1.00      1120       0.42
seq20b.npz     5677     1.00      5677       0.61
seq20c.npz     3550     1.00      3550       0.61
```

`human01` 的 `dist` 与坐标不同源（`corr = 0.06`）→ `demo_audit.py` 判 NO，已排除。

### bug 4：`agent.py` 依赖一个不存在的画面流

```
File "runtime/agent.py", line 257, in main
    w, h, _ = cap.read_header()
ConnectionError: cap stream closed
```

设备侧只有 `nrtact` / `nrtread` 两个 daemon，**`nrtcap` 没跑**（9702 有 forward 但无进程监听）
→ `agent.py` 一条命令都跑不通，尽管它才是「内存推理」的主入口。

---

## 3. 24 维契约（`runtime/obs_contract.py`）

```
v[ 0] hp_self        我方血量 / max
v[ 1] hp_opp         对手血量 / max
v[ 2] hp_diff        hp_self - hp_opp
v[ 3] chakra_self    奥义点 / 4
v[ 4] chakra_opp     对手奥义点 / 4        ← 面板当前 orbs_opp = None
v[ 5] in_range       dist < HIT_RANGE(0.34)      [位置类]
v[ 6] sub_ready      替身可用（受击 且 有豆）
v[ 7] sub_cd         替身剩余 CD 归一化
v[ 8] btn_attack     普攻可用度
v[ 9] btn_skill1     一技能可用度
v[10] btn_skill2     二技能可用度
v[11] btn_skill3     三技能可用度
v[12] btn_sub        替身可用度
v[13] item_summon    通灵可用度
v[14] item_scroll    秘卷可用度
v[15] self_x         我方 u = x 归一化           [位置类]
v[16] self_y         我方 v = (y+z)/√2 归一化     [位置类]
v[17] opp_x          对手 u 归一化               [位置类]
v[18] opp_y          对手 v 归一化               [位置类]
v[19] dist           地面距离 / DIST_NORM(15.727) [位置类]
v[20] facing         方位角 cos（替身原布尔量）   [位置类]
v[21] rel_sin        方位角 sin                  [位置类]
v[22] opp_protect    对手保护/霸体（暂无内存来源）
v[23] no_hit_time    多久没命中 / 上限
```

### NaN 语义（重要）

**位置类 8 维（`5,15,16,17,18,19,20,21`）在坐标源失效时写 `np.nan`，绝不写 0。**

写 0 等于告诉模型「角色就在原点、敌人也贴着」—— BC 会训成「永远贴脸」。
`obs_contract.check()` 会把这些帧判为坏帧；训练侧按 `usable` / `POS_IDX` 掩码丢掉。

---

## 4. 坐标系（`runtime/field_norm.py`）

内存里的位置三元组**不是**欧氏 XYZ：

```
x 轴   (1, 0, 0)            ← 横向，纯 x
水平   (0, 1, 1)/√2         ← 前后，y 与 z 等量联动
高度   (0, 1, -1)/√2        ← 垂直
```

所以：

```python
u = x
v = (y + z) / √2                       # 水平面第二轴
height = (y - z) / √2                  # 真实高度
ground_dist(a, b) = sqrt(Δx² + ((Δy + Δz)/√2)²)
standing = abs(y - z) < 0.35           # 站立判据，不要拿 y 绝对值比常数
```

**每局的 y/z 基准都会变**（实测 `y=-2.45,z=-2.50` 与 `y=-2.588,z=2.032` 都出现过），
唯一不变量是 `x` 轴与「站立时 y ≈ z」。

### 实测场地包围盒（`models/field_bounds.json`）

```
u: -7.737 ~ 7.743   宽 15.480
v: -3.873 ~ -1.097  深  2.776
```

**纵深只有 2.78，不是 15.3** —— 这个训练场是一条约 15.5 × 2.8 的窄长条。
（曾用 3 s 长按测量，怀疑被场景挡住；后来用 6 s 长按复核，`N/S` 反复撞到同一对极值，
确认不是测量不足。）

---

## 5. 验证命令

```bash
# 契约本身
py runtime/obs_contract.py

# 坐标层（应与面板 dist 一致）
py runtime/field_norm.py

# 场地包围盒（会走动，约 30 s）
py runtime/field_bounds.py --hold 3.0

# 环境自检（真实设备）
py runtime/nrt_env.py --check

# 示范数据体检
py train/demo_audit.py

# 造 BC 样本
py train/build_bc.py --in ../.cap --out ../data/bc.npz --stats

# 训纯数值 BC（可与 PPO 共用权重）
py train/train_bc_num.py --npz ../data/bc.npz --epochs 40

# PPO 离线数值自测（不连设备）
py train/train_ppo.py --dummy --steps 600 --rollout 200

# PPO 真实环境
py train/train_ppo.py --init train/ckpt/bc_num.pt --steps 4000 --rollout 256
```

---

## 6. 改这条链时必须遵守的三条

1. **加维度/改语义，只改 `runtime/obs_contract.py` 与 `nrt_env.STATE_KEYS`，然后同步
   `build_bc.to_state()` 的文档与实现** —— 不允许任何文件「自称」与 nrt_env 一致却自己定义。
2. **位置类失效一律 NaN**，靠 `usable` / `check()` 过滤，不靠填默认值。
   已经吃过一次「`_clip01(nan) == 1.0` 静默污染 4000 帧」的亏。
3. **`bc22.onnx` 是 32 维 + 图像**，只能通过 `obs_contract.to_num32()` 派生，
   不要试图把 24 维直接灌进它，也不要把它的权重当成 24 维链的一部分。

---

## 7. 2026-11-04 二次修复（用户报「两套 24 维 + PPO 被坐标 NaN 搞崩」）

### 7.1 为什么又冒出「两套 24 维」

`build_bc.to_state()` 虽然在 11-04 早些时候改成「按 STATE_KEYS 逐项填」，但它仍是
**第二份实现**：同一个 v[15..21] 由 `field_norm` 重算一遍，与 `nrt_env.observe()`
的输出逐位对比，实测并不相等（51173 条样本）：

```
v[17] opp_x   31.6% 的行不同      v[18] opp_y   66.0% 的行不同，最大偏差 2.49
v[15] self_x   4.5%                v[16] self_y   7.2%
v[20] facing   7.3%                v[21] rel_sin  7.5%
```

偏差来源有三个，全部是「重算」这件事本身带来的：

1. **没有裁剪**：`nrt_env` 用 `_clip01()` 把 uv 压到 [0,1]，`build_bc` 直接写裸值，
   实测越界到 `-0.08 ~ 3.49`，违反 `observation_space` 的同时让模型看到两种量纲。
2. **包围盒版本不同**：`field_bounds.json` 的 `v ∈ [-3.87, -1.10]` 只覆盖 94.9% 的实测
   坐标（每局 y/z 基准都会平移，极差 3.18），越界部分靠 `_clip01` 兜着；重算路径一旦
   忘了裁剪就漏出去。
3. **半帧失效**：旧实现只判 `dist`，`rel_cos/rel_sin` 缺失时会把 v[20]/v[21] 写 NaN、
   却把 v[5]/v[15..19] 当成有效坐标留下 —— 「旧位置 + 新朝向」比整帧丢弃更有害。

旧数据集 `data/bc_main1.npz` 就是受害者：`usable` 字段自称 100% 可用，实际有
**9995/18680（53.5%）** 行的位置类维度越出 [0,1]。

### 7.2 修复后的唯一路径

**采集器落盘的 `obs` 就是契约本身**（`autoplay.yield_panel` 写的是 `nrt_env.observe()`
的返回值），`build_bc.to_state()` 现在：

```python
_obs = rec.get("obs")
if isinstance(_obs, (list, tuple)) and len(_obs) == STATE_DIM:
    return 逐位拷贝(_obs), 动作索引      # 不再重算
# 只有旧 rollout（没有 obs 字段）才走重算分支，重算严格复用
# nrt_env._clip01 / HIT_RANGE / DIST_NORM，并保证位置类整块同生同死
```

配套的契约单测（新增）：

```bash
py train/build_bc.py --selftest
# [selftest] 扫描 51173 条：带 obs 51173 条、走派生 0 条
# [selftest] 与录制 obs 最大偏差 0（必须 0）
# [selftest] 派生路径与 nrt_env 最大偏差 0（必须 < 1e-6）
# [selftest] PASS 24 维契约一致
```

### 7.3 坐标 NaN 为什么会「搞崩 PPO」

不是 NaN 本身崩，而是 NaN 一路穿到底：

| 环节 | 旧行为 | 后果（实测） |
|---|---|---|
| `_clip01(nan)` | 返回 **1.0** | 坏坐标静默变成「距离最远」，不报错 |
| `float(st.get("hp_self") or 0.0)` | `nan or x` → nan（nan 是 truthy） | nan 进 reward |
| `int(round(ch_s))` | `ValueError: cannot convert float NaN to integer` | observe 直接抛异常 |
| 网络前向 | logits/value 全 nan | `Categorical` 抛 `Expected parameter logits ... invalid values` |
| 反传 | 一步 nan loss | **10/10 参数张量变 nan，之后每步都 nan**，只能重开 |
| 全零掩码 | Categorical 退化成均匀、`log_prob` 恒 0 | 不报错，训练信号静默归零 |

复现命令（修复前）：

```bash
py -c "print(max(0.0, min(1.0, float('nan'))))"          # 1.0
py train/train_ppo.py --dummy --steps 600               # 随机状态，看不出问题
```

### 7.4 现在这条链的护栏（`runtime/nrt_env.py` / `train/train_ppo.py`）

1. `_num()` + NaN 安全 `_clip01()`：`nan` 不再变 1.0，`nan` 保持 `nan` 由上层判坏帧。
2. 位置块**整块**失效：`dist` / `rel_cos` / `rel_sin` 任一缺失 → v[5,15..21] 全 NaN。
3. `info["obs_ok"]`：每步由 `np.isfinite(obs).all()` 判定，训练侧可直接用。
4. `compute_reward()` 遇到任何一端血量是 nan → 返回 `(0,0,0)`，绝不把 nan 交给 GAE。
5. `Rollout.add()` 逐字段 `isfinite` 体检，坏样本**拒收**（`return False`，计数器 +1）。
6. `ppo_update()` 更新前再筛一次；`safe_mask()` 保证掩码非空；`nan loss` / 非有限梯度
   直接跳过该 batch（`opt.zero_grad(set_to_none=True)`），权重保持可用。
7. 每个 iter 打印 `skip`（坐标坏帧数）与 `nan`（被拦下的 nan batch），并在参数出现
   非有限值时立刻停机（`param_bad`）。
8. 真机模式连续 3 轮全是坏帧 → 直接退出并提示
   `py runtime/pos_live.py --save`，不再「一直打印继续采集」地挂死。

### 7.5 验证（不需要真机）

```bash
py train/build_bc.py --selftest                       # 契约一致
py train/build_bc.py --in ../.cap --glob "teach-1104-*.jsonl" --out ../data/bc_v2.npz --drop-still
py train/train_bc_num.py --npz ../data/bc_v2.npz --epochs 30 --out ckpt/bc_v2.pt
py train/train_ppo.py --replay ../data/bc_v2.npz --steps 8000 --rollout 512 \
    --init ckpt/bc_v2.pt --nan-rate 0.08              # 故意注入 8% 坐标 NaN
```

`--replay` 就是为此加的：用真实数据集回放完整 PPO 循环（含真实掩码逻辑），
并在指定比例的行上把位置类 8 维置 NaN。预期输出每轮都是
`skip ≈ 8%`、`nan 0`、`权重有限 True`。真机坐标源当前是死的
（`pos_live.read()` 返回 `-12345` 哨兵、`models/pos_field.json` 的 pid 还是上一局的 21364），
这时 `nrt_env --check` 的 24 维里 v[5,15..21] 全是 `nan`、`mask` 只剩移动键 ——
这正是设计行为，而不是崩溃。
