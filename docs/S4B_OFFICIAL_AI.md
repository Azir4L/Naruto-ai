# 阶段 4 重写：直接用游戏内置 AI 模型（S4b）

> 2026-11-03 发现 `models/nn/` 下的官方 `.tflite` 模型后，
> 原 `docs/TRAINING_PLAN.md` 的 S5「从零 BC」路线需要改。

## 为什么改路线

原计划：自己采集 400 步数据 → BC → PPO。问题：
- 采的 400 步是「脚本策略」不是高手操作，BC 上限就是脚本水平；
- 要覆盖 3 个忍者 × 22 维动作，样本量远远不够；
- PPO 从零训练要 1e6+ 步（现实 3~8 步/s → 几十小时）。

现在有：**官方五档 PVE 人机模型（下忍/中忍/上忍/暗部/影），5.4~14.6 MB，CPU 1 ms 推理。**
它们是腾讯自己训练出来的 PPO 策略（net 名 `actionfight_ppo`），比我们自采数据强得多。

## 新路线（S4b → S5b → S6b）

### S4b：跑通官方模型的推理接口 ✅（已完成）
```python
from ai_edge_litert.interpreter import Interpreter
it = Interpreter(model_path="models/nn/pata_ai_ying_model.tflite")
it.allocate_tensors()
# 13 个输入，见 docs/NN_MODELS.md §2
# 4 个输出：mask_action_ud[1,3] / mask_action_lr[1,3] / mask_action_fight[1,21] / v[1]
```
实测五个模型全部 1.0~1.1 ms（RTX 5060 笔记本 CPU），输出为**对数几率**（未 softmax）。

### S5b：搞清 `state_normalized[1008]` 的语义 ← **当前阻塞点**
这是唯一的关键未知。三条并行的路子：

**① 顺内存找 TFLite interpreter 的输入张量（首选）**
- 已知 `element_normals` / `action_mask_fight` / `hit_skill_ids` 的**字符串在进程内存里**
  （`nrtclass --str` 分别 12 / 17 / 1 处命中），但 `--refs` 找不到指向它们的指针 →
  说明 TFLite 用的是「扁平 buffer + 偏移」而非字符串指针表。
- 改路子：找 `libtensorflowlite` 的 `Interpreter::Invoke` 调用点。
  可以用 `nrtclass --str tensorflow` / `--str tflite` 先确认 so 名，
  再按「`state_normalized` 是 1008×4 = 4032 字节的 float 缓冲」这个特征去搜。
- **最实用的判据**：`state_normalized` 里必然包含**双方血量**（归一化 0~1）、
  **双方坐标**（-8~8）、**双方 CD**。可以用我们已知的内存血量字段反查。

**② 对比五档模型的差异来推断**
- 五档模型输入签名完全一致 → 同一个特征工程。
- `xiaren_2` 与 `zhongren` **文件大小完全一样（5661333 字节）**，但输出不同 →
  八成为了「同一个网络不同权重」。
- 若能找到同一个忍者打不同难度时的行为差异，可反推哪些位在起作用。

**③ 抓 TFLite 的 invoke 输入（最直接）**
- `libtensorflowlite` 的 `Interpreter::Invoke()` 是虚函数，进去前所有输入张量已就位。
- 用 `nrtread` 在 invoke 前后 dump 一块可疑 buffer，比对上一步的状态变化。
- 或者更省事：**写一个 frida hook**（但 frida 在这台雷电上不可用，见 `docs/NINJA_NUMBERS` 前的记录）。
- **替代方案**：用 `/proc/<pid>/mem` + 定时采样，找「每帧都变、1008 个 float 连续、
  值域在 [-10, 10]」的 buffer。

### S6b：用官方模型当教师/对手
一旦拿到 `state_normalized` 的构造方法，就可以：
1. **BC**：把我们的真实状态转成 1008 维喂给「影」模型，拿 `mask_action_fight` 的 argmax 当标签；
2. **对手池**：让「暗部」「影」在训练环境里当对手（`train/opponent_pool.py` 加两个 `NNPolicy` 类）；
3. **对照**：把「下忍」模型也放进去，测「抓失误」能力。

## 立即可做的（不依赖 1008 维解密）

### A. 当对手池成员（不需要知道状态语义！）
之前说「必须在设备内跑」，其实不然：
- 对手模型只需要**它在游戏里自己动**，而我们不需要读它的内部状态。
- 但模型要在**设备侧**跑才能直接接管敌人 AI —— 游戏本来就在用它。
  **训练场里「敌人攻击」开关打开时，敌人就是由这套 PVE 模型驱动的。**
- 所以「让强 AI 当对手」这件事**已经天然实现**：
  `修炼宝典 → 模拟挑战 → 选难度` 就是选 `pata_ai_{xiaren,zhongren,shangren,anbu,ying}_model.tflite`。
- **新动作**：把 `arena.py` / `battle.py` 的入场流程加一个「难度参数」，
  用不同难度当 HELT 对手池的不同成员。这条路**今天就能跑通**。

### B. 自己这边用官方策略（需要 1008 维）
暂时做不了，但可以先做「离线蒸馏」：
- 随机生成 1008 维状态 → 喂「影」模型 → 拿到动作分布 →
  训练一个「状态→动作」的**我们自己的小网络**（输入 24 维，输出 21+3+3）。
- 问题：随机 1008 维的状态和真实状态分布差太远，蒸馏出来没用。
- **所以还是得先解密 1008 维。**

## 结论：优先级排序

| 优先级 | 任务 | 依赖 | 预计 |
|---|---|---|---|
| **P0** | 给 `arena.py`/`battle.py` 加难度参数，用「暗部/影」当训练对手 | 无 | 30 min |
| **P1** | 解密 `state_normalized[1008]` 的语义 | 内存扫描 | 待定 |
| P2 | 用官方模型当 BC 教师 | P1 | — |
| P3 | 自己训练 PPO | P1 或至少 P0 | — |
