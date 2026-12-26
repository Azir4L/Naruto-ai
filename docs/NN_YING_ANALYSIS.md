# 影模型（`pata_ai_ying_model.tflite`）逆向分析

> 数据来源：`tools/nn_probe.py`（架构 + 逐维敏感度扫描），2026-11-03。
> 结论全部可复现：`py tools/nn_probe.py --arch --model ying`、`--sense --model ying`。

---

## 1. 网络结构（从张量名直接读出来的）

```
输入 13 路 → 各自 embedding/编码 → 拼接 → DNN(l1 l2 l3) → 3 个动作头 + 1 个 value 头

分支（按张量名）：
  state_normalized[1008]  → l_state_normalized_self [256, 504]   （前半 504 维）
                          → l_state_normalized_opp  [256, 504]   （后半 504 维）
  char/item/psy/skill ids → skill_embed_flatten_dense [256,256]→[256,384]
  element_ids[120]/hit_skill_ids[60] → element_flatten_dense [128,128]→[128]
  element_normals[2280]   → element_flatten_dense [128,128]→[128]
  → input_layer_concat_dense [512,640] → [512,512]
  → l1 MatMul [512, 1027]
  → l2 MatMul [256, 512]
  → l3 MatMul [256, 256]
  → logits_p_action_fight [21,256] / logits_p_action_lr [3,256]
    / logits_p_action_ud [3,256] / logits_v [1,256]
```

算子统计（100 个）：`FULLY_CONNECTED 17 / RESHAPE 20 / GATHER 14 / SPLIT 9 / CONCATENATION 8 /
CONV_2D 4 / MAX_POOL_2D 4 / LOG 3 / MAXIMUM 3 / MUL 4 / ADD 4 / CAST 4 / DELEGATE 2`。

**没有 LSTM / GRU / ATTENTION → 纯前馈（无记忆）**，决策完全由当前帧输入决定。
`CONV_2D ×4 + MAX_POOL_2D ×4` 出现在 `element_normals[1,2280]` 分支上，说明它被重排成「元素矩阵」再做卷积。

`LOG + MUL + MAXIMUM` 组合是 **masked softmax**：`logits + log(mask)` 再 `max`，非法动作被压到极低。

## 2. ★ 1008 维的结构：6 × 168

单维敏感度扫描（每次只把一维置 1，看三个动作头 + v 的 L1 变化）给出：
```
敏感度 max=927.9  mean=24.7  nonzero=1008/1008（每一维都被用到，没有死维）
```
最敏感的前 6 名：
```
dim  861  sens 927.9   → fight_argmax 4
dim  693  sens 912.7   → fight_argmax 4
dim  525  sens 778.4   → fight_argmax 4
dim  863  sens 563.2   → fight_argmax 19
dim  695  sens 486.8   → fight_argmax 19
dim  527  sens 468.4   → fight_argmax 19
```
**525 / 693 / 861 相差恰好 168；527 / 695 / 863 也一样。**
配合 `l_state_normalized_self/opp = [256, 504]`（504 = 3 × 168）：
→ **`state_normalized` = 6 块 × 168 维，前 3 块给我方、后 3 块给对手。**

### 块内偏移的高敏感位置
```
offset 21（块0/1/2 的 dim 21, 189, 357）sens ≈ 147 → 改 argmax 到 6
offset 23（块0 的 dim 23）           sens ≈ 116 → 改 argmax 到 6
offset 21/23（块3/4/5）              sens ≈ 800~930 → 改 argmax 到 4/19
```
**道理很直白：21 / 23 这种「同一偏移在每块重复、且改动它直接翻转动作选择」的维度，就是「血量类」字段。**
（差值 2 说明中间夹了一个 ratio 或 pad —— 和 `HealthBar` 里 `+0x18 cur / +0x20 max` 的 8 字节间隔是同一种排版习惯。）

### 其余重要维度
```
dim 540 (块3+36)  sens 154  → argmax 6
dim 359 / 357 (块2) sens 146 → argmax 6
dim 115 (块0+115) sens 114  → argmax 5
dim 682/850/514 (块3/5/3 + 10) sens ≈115 → argmax 8
dim 903/738 (块5/4 + 63) sens ≈ 75    → argmax 9
```
块内 36 / 63 / 115 这类偏移，大概率是 CD / 距离 / 状态位。

## 3. 三个动作头的语义

| 输出头 | 维度 | 含义 |
|---|---|---|
| `mask_action_ud` | 3 | 上 / 中 / 下（纵向） |
| `mask_action_lr` | 3 | 左 / 中 / 右（横向） |
| `mask_action_fight` | 21 | 21 个战斗动作（含 3 技能 + 普攻 + 秘卷 + 通灵 + 子技能 ×2 + 替身 + 连招…） |
| `v` | 1 | PPO 的 value |

**注意：没有「摇杆方向」单独的输出头。** 移动 = `ud × lr` 的组合（3×3=9 种，其中 中/中 应该就是不动）。
这和我们 22 维扁平动作空间（8 向 + still + 13 动作）是**两种不同的分解**：
- 官方 = 纵 3 × 横 3 × 动作 21
- 我们 = 方向 9 × 动作 13（扁平 22）

## 4. 回答「能不能在影模型基础上训练」

### 4.1 技术上可以 —— 权重是明文浮点，可直接提出来
`tflite` 的 `FULLY_CONNECTED` 权重张量（`l1/MatMul [512,1027]` 等）**没有加密、没有量化**
（`Quantization` 的 scale 长度为 0），可以用 `tools/tfinspect.py` 的同一套 flatbuffer 接口直接读出来，
在 PyTorch 里重建一个逐层对齐的网络，**加载全部权重后做 fine-tune**。

工作量估计：
| 步骤 | 难度 | 说明 |
|---|---|---|
| 导出权重到 `.npz` | 低（半天） | flatbuffer 遍历 tensors，按名字取 |
| PyTorch 重建网络 | 中（1 天） | 要还原 4 个 CONV_2D + 20 个 RESHAPE 的数据重排，最容易错 |
| 对齐验证 | 中 | 同一输入两边输出差 < 1e-4 才算重建成功 |
| fine-tune / 蒸馏 | 中 | 需要真实 `state_normalized` 才能喂数据 |

### 4.2 但真正的瓶颈不是模型，是 **`state_normalized[1008]` 的构造方法**
没有它，你既不能喂数据给影模型，也不能用它当 BC 教师。**这是唯一的关键未知。**

三条解法（按性价比）：
1. **内存里找 TFLite interpreter 的输入 buffer**（首选）
   已知 `element_normals` / `action_mask_fight` / `hit_skill_ids` 字符串在以进程内存里
   （`nrtclass --str` 命中 12 / 17 / 1 次），说明 interpreter 对象存在。
   `state_normalized` 是 1008×4 = **4032 字节的连续 float**，特征明显：
   定时采样找「4032 字节块、每帧都变、值域 [-10,10]、**6 段×168 结构**」的 buffer。
   现在有了「6×168」这个结构特征，搜索精度会高一个量级。
2. **逆向 `libtensorflowlite` 的调用点**，看谁在写这块 buffer（改内置 so 或用 `/proc/mem` 反查）。
3. **黑盒拟合法**：如果我们能自己构造「已知状态」的对局（训练场可控），
   用「血量/坐标/CD 都已知」的时刻去比对 buffer 内容，反推每一维。

### 4.3 省事程度评估（老实说）
- **省掉的部分**：网络结构设计、PPO 调参、对手难度分级 —— 这些腾讯已经做好了。
- **省不掉的部分**：状态特征工程（1008 维怎么写），这恰恰是最难的一环。
- **所以**：如果目标是「让 AI 打得像人」，直接用**对手侧**的影模型（游戏里选难度就有）最省事；
  如果目标是「自己这边由我们的网络接管」，那**必须先扒出 1008 维**，否则这条捷径是关着的。

## 5. 立即可用的（零解码成本）

- **难度即对手强度**：`修炼宝典 → 模拟挑战` 里那条竖排「身经百战 · 暗部1阶」左侧有 `‹ ›` 箭头
  （`(152,630)`），可以切换不同难度 —— 对应不同 `.tflite`。
  → **HELT 对手池可以直接用「下忍/中忍/上忍/暗部/影」五档**，不需要任何模型解码。
- 模型文件已备份在 `models/nn/`（5 个，共 52 MB）。

## 权重提取与复原（2026-11-04 完成，可复现）

**结论：官方五档模型的权重全部是明文 float32，可以完整提取成 PyTorch，并逐层复现。**

- 工具：`tools/ying_torch.py`（提取 + 构建 `nn.Linear`）、`tools/verify_ying.py`（对拍）。
- 产物：`tools/ckpt/ying_{下忍,中忍,上忍,暗部,影}.pt`（5.6 / 5.6 / 8.4 / 10.7 / 10.7 MB）。
- 参数：下忍/中忍 1,408,284；上忍 2,097,052；暗部/影 2,662,684（仅 FC 部分）。

### 五档不是同一架构

| 档 | 张量数 | FC 层 | concat 宽度 | 嵌入表 |
|---|---|---|---|---|
| 下忍 / 中忍 | 73 | 13 | 无 concat 主干 | 无 |
| 上忍 | 131 | 16 | 1408 | 有 |
| 暗部 / 影 | 142 / 139 | 17 | 1536 | 有 |

→ **不能共用一份结构定义**，必须按 tflite 实际张量形状构建（`ying_torch._fc_layers()` 已这么做）。

### 逐层对拍结果（相对误差，判据 < 1e-3）

```
下忍 13 层 1.80e-07 OK    中忍 13 层 2.72e-07 OK    上忍 16 层 2.87e-07 OK
暗部 17 层 5.21e-07 OK    影   17 层 4.79e-07 OK
```

主干端到端（用 tflite 真实 `l1` 输入跑复原的 `l1→l2→l3→四头`，与 tflite 四输出比）：

```
下忍 1.53e-05 OK   中忍 7.63e-06 OK   上忍 1.53e-05 OK
暗部 7.63e-06 OK   影   7.63e-06 OK
```
且**四个输出头的 argmax 逐档完全一致**（fight/lr/ud/v）。

### 两个必须记住的坑

1. **`experimental_preserve_all_tensors=True` 必须配 `OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES`**。
   开着 XNNPACK delegate 时读到的是 delegate 内部的第二份缓冲，逐层误差高达 **1.2**（关掉后 3e-05）。
2. **FC 的名字缓存不能按 `id(interpreter)` 建索引**。Interpreter 被 GC 后 id 会被复用，
   按 id 缓存会把上一档模型的层表套到下一档，症状是 `mat1 and mat2 shapes cannot be multiplied (1x1140 and 64x13)`。

### 网络结构（影，从 tflite 实际层形状读出）

```
state_normalized[0:504]   → l_state_normalized_self  (504→256)
state_normalized[504:]    → l_state_normalized_oppo  (504→256)
skill 嵌入(384)           → skill_embed_flatten_dense_* (384→256)
element 嵌入(128)         → element_flatten_dense_*     (128→128)
   concat(256,256,128)=640 → input_layer_concat_dense_* (640→512)
concat(scene[3], self512, opp512)=1027 → l1 (1027→512) → l2 (512→256) → l3 (256→256)
l3 的 256 维 → 四头：fight(21) / lr(3) / ud(3) / v(1)
```

## 在官方模型基础上继续训练（`train/adapter_ying.py`）

既然主干可复原，最实用的路线是**冻结官方主干，只训一个适配层**：

```
obs24 ──[可训练 Adapter 24→256→256→1008]──> state_normalized
                                    │
                          [官方主干，冻结 2.66M]  → l1/l2/l3
                                    │
                    fight[21] / lr[3] / ud[3] / v[1]
                                    │
                    └──[可训练 head 27→256→22]──> 我们的 22 维动作
```

- 可训练参数 **344,070**（Adapter 262K + head 82K），主干 2,662,684 全部冻结。
- 我们**没有**的输入（skill 嵌入 384、element 嵌入 128、scene 3）一律喂零 —— 主干会自己学到「零=中性」。
- 用法：
  ```
  py adapter_ying.py --dummy                                  # 链路自检
  py build_bc.py --in ../.cap --out ../data/bc.npz
  py adapter_ying.py --npz ../data/bc.npz --epochs 40 --difficulty 影 --save ckpt/adapter_影.pt
  ```
- 实测（当前数据）：`val_acc 0.500`（85 条坐标可用样本，动作只覆盖 5 类，样本量严重不足，数字仅供链路验证）。

### 这条路线真正欠缺的不是权重，是数据

`state_normalized` 的 1008 维里**我们只知道 6 处**（`b*168+21` / `b*168+23` 是血量类，`b*168` 是距离）。
其余维度用 Adapter 自己学「从 24 维编出 1008 维」，等价于让网络重建它自己的输入 —— 只有在**采集量足够**
（万级带坐标的 frame）之后才有意义。当前 `data/bc.npz` 只有 85 条可用，所以现阶段它的价值是：
**验证链路通、权重可载、梯度可回传**，而不是立刻产出能打的策略。
