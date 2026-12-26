# 游戏内置 AI 模型分析（`models/nn/`）

来源：设备上 `/sdcard/Android/data/com.tencent.KiHan/files/999/NNTrain/`，
由 B 站 UP「白狗/Ying」的视频 BV1n4aY61EUP 指路（他直接跑游戏导出的「影」模型）。
2026-11-03 拉取分析。

---

## 1. 目录清单（21 个 `.tflite` + 4 个加密 lua）

### 五档难度对手模型（官方 PVE 人机，正好对应视频里说的「下忍/中忍/上忍/暗部/影」）
| 文件 | 大小 | 算子数 | 说明 |
|---|---|---|---|
| `pata_ai_xiaren_2_model.tflite` | 5.40 MB | 37 | **下忍** |
| `pata_ai_zhongren_model.tflite` | 5.40 MB | 37 | **中忍** |
| `pata_ai_shangren_model.tflite` | 10.25 MB | 91 | **上忍** |
| `pata_ai_anbu_model.tflite` | 14.60 MB | 104 | **暗部** |
| `pata_ai_ying_model.tflite` | 14.60 MB | 98 | **影**（视频里跑的就是这个） |

### PVP 匹配用模型
`pvp1_casual_68.tflite` / `pvp2_casual_68.tflite` / `pvp3v3_casual_68_new.tflite` /
`pvp3v3_casual_68_old.tflite` / `pvp_casual_67.tflite` / `pvp_casual_68.tflite`（均 ~15.4 MB）

### 其他
`pve_casual_act1009v1.tflite`（~15.4 MB，特定忍者 1009 的 PVE 策略）、
`warm_ai_general_model.tflite`（5.4 MB）、`warm_ai_hot_model.tflite`（9.6 MB）、
`humanLike_model_1.tflite` / `humanLike_model_b_c.tflite` / `humanLike_20_40_without_trag.tflite`（拟人化模型）、
`act1059_ying_without_trag.tflite` / `act1059_ying_zetsu_without_trag.tflite` / `act_1009_without_trag.tflite`。

加密脚本：`v1.lua.enc` / `v2.lua.enc` / `v2_simple.lua.enc` / `pvp_warm.lua.enc` / `hotfix.lua.enc`（AES 加密，需 key）。

---

## 2. ★ 模型签名（五档**完全一致**，这是最重要的发现）

```
INPUTS  (13 个)
  char_ids          INT32    [1, 2]       ← 双方忍者 id
  item_ids          INT32    [1, 2]       ← 双方秘卷 id
  psy_ids           INT32    [1, 2]       ← 双方通灵 id
  skill_ids         INT32    [1, 6]       ← 每方 3 个技能 id
  skill_names       INT32    [1, 30]
  element_ids       INT32    [1, 120]
  hit_skill_ids     INT32    [1, 60]
  scene_normalized  FLOAT32  [1, 3]
  state_normalized  FLOAT32  [1, 1008]    ← 主体状态向量
  element_normals   FLOAT32  [1, 2280]
  action_mask_ud    INT32    [1, 3]       ← 上/中/下 三选一
  action_mask_lr    INT32    [1, 3]       ← 左/中/右 三选一
  action_mask_fight INT32    [1, 21]      ← 21 个战斗动作

OUTPUTS (4 个)
  mask_action_ud    FLOAT32  [1, 3]       上中下
  mask_action_lr    FLOAT32  [1, 3]       左右
  mask_action_fight FLOAT32  [1, 21]      21 个战斗动作
  v                 FLOAT32  [1]          value（PPO critic）
```

### 这几条事实推翻了我们原来的几个假设
1. **动作空间不是 22 维扁平**，而是 **3 个头：上中下(3) + 左右(3) + 战斗动作(21)**。这正是
   `docs/NINJA_NUMBERS` 里子 agent 引的 Kanervisto 2020 结论（Discrete 拍扁没好处）。
   → **`nrt_actions.py` 的 22 维扁平契约可以保留用于自己的训练，但要对齐官方就得改因子化多头。**
2. **net 名 `actionfight_ppo`** → 官方也是 **PPO**，输出带 `v`（critic）。
3. **状态是 1008 维 + 2280 维 element_normals + 3 维 scene**，远大于我们现在的 `STATE_DIM=24`。
4. 输入里明确有 `char_ids / item_ids / psy_ids / skill_ids` → **一个模型通吃所有忍者**，
   靠 id embedding 区分。这与我们「三份独立模型」的结论相反 —— 官方用的是**单模型 + id 条件化**。
5. `*_without_trag` 系列（trag = 悲剧？）说明有「去掉某类行为」的变体模型。

---

## 3. 内存里能找到的痕迹

`nrtclass --str` 实测（pid 17732）：
```
element_normals    hits 12      ← 张量名在内存里
action_mask_fight  hits 17
hit_skill_ids      hits 1
state_normalized   hits 0       ← 主体输入名被优化掉了
actionfight_ppo    hits 0
```
→ `element_normals` / `action_mask_fight` 的字符串存在，说明 **TFLite 解释器对象在进程内**，
   可以顺着这些字符串找到 interpreter 对象，进而**读它每帧喂进去的状态向量**。

## 4. 这批模型能怎么用（三条路）

| 用法 | 说明 | 价值 |
|---|---|---|
| **① 教师模型（BC）** | 把 1008 维状态喂给它，拿 3 个头当「专家动作」，蒸馏进我们的小网络 | ★★★ 省掉自己采集好人操作 |
| **② 对手池成员** | 训练时用「暗部/影」当对手模型（HELT 池里的强对手） | ★★★ 直接有强对手 |
| **③ 反面教材** | 「下忍」模型的输出当弱对手，练「抓失误」 | ★★ |

**但前提是搞清 `state_normalized[1008]` 的每一位是什么。**
两条路子：
- 顺内存找 interpreter 输入张量（`element_normals` 字符串是抓手）；
- 逆向 `libtensorflowlite` 调用点看谁在写这块 buffer。

---

## 5. 和其它文档的关系
- `docs/VIDEO_NOTES.md`：两个视频的要点与偏移链。
- `docs/NINJA_NUMBERS.md`：三忍者的官方 CD / 判定范围 —— 与本文件的模型签名互补。
- `docs/TRAINING_PLAN.md`：原计划「三份独立模型」需要按本文件 §2.4 修订。

## 补充（2026-11-04）：权重可提取，已在 PyTorch 里逐层复现

- `tools/ying_torch.py --export all` → `tools/ckpt/ying_*.pt`；`tools/verify_ying.py` 做对拍。
- 五档逐层相对误差 **1.8e-07 ~ 5.9e-07**，主干端到端 **7.6e-06 ~ 1.5e-05**，四个输出头 argmax 全部一致。
- 五档架构不同（13/13/16/17/17 层 FC），**不能共用一份结构定义**。
- 必须关 XNNPACK delegate（`OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES`），否则中间张量读到的是第二份缓冲。
- 在官方主干上继续训练的适配层方案见 `docs/NN_YING_ANALYSIS.md` 末节与 `train/adapter_ying.py`。
