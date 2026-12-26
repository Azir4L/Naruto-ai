# 官方 AI 的输入结构：`FighterState` / `AgentInferState`（从 `libLocalAIService.so` 反解）

> 2026-11-06 突破。结论先行：**观测维度不用再自己猜了**——游戏自带 AI 的输入
> schema 就明文躺在 `libLocalAIService.so` 的 `.rodata` 里，已完整解出 72 个消息定义，
> 落盘 `models/nn/state_schema.json`。

## 1. 为什么之前找不到

之前所有失败都源于一个错误假设：**以为「官方的 1008 维观测」是一个可以直接在内存里
扫到的 float 数组**。于是试了八个判据（平滑度、lag-1 自相关、`6×168` 结构、值域、
`TFL3` magic、张量描述符、权重字节指纹、被排除段重扫），全灭；每个都被垃圾数据
假过一次（3078-float 白噪声块 `lag-1 自相关 p50=0.012`、`-1.7e38` 块 `smooth≈0`、
651-float「前 4 拍恒定后整块归零」其实是一份已释放的权重副本）。

正确的位置不是内存，是**二进制文件**：

```
400039200000-4000396f3000 r--p  .../lib/arm64/libLocalAIService.so   (5,276,224 B)
400023400000-400023617000 r--p  .../lib/arm64/libRoosterNN.so        (2,249,624 B, MNN 引擎)
```

`libLocalAIService.so` 里有 199 处 `tflite`、156 处 `TfLite`、XNNPack delegate、
`FULLY_CONNECTED`、`UNIDIRECTIONAL_SEQUENCE_RNN`，以及全部张量名
（`state_normalized` / `scene_normalized` / `hit_skill_ids` / `element_ids` /
`element_normals` / `buff_ids` / `motion_ids` / `vkey_virgations` /
`trajectory_info_state` / `action_mask_ud|lr|fight` / `skill_names` / `psy_ids` / `item_ids`）。

`.rodata` = `off 0x439c00 / size 231392`，其中 `0x43d180` 起是**明文 FileDescriptorProto**：

```
\x0cFighterState\x12\x0f\n\x07char_id\x18\x01 \x01(\x05\x12\x15\n\x03pos\x18\x02 \x01(\x0b2\x08.Vector3...
```

`0x43f140` 起是张量名表（NUL 分隔）。用自写的 wire-format 解析器（`proto_find.py`
的 `rv` / `pm`）扫出 72 个消息定义 → `models/nn/state_schema.json`。

## 2. `AgentInferState` —— 官方 AI 的全部输入

```protobuf
message AgentInferState {
    float        time_left    = 1;   // 本回合剩余时间
    FighterState self_state   = 2;   // 我方
    FighterState oppo_state   = 3;   // 对手
}
```

就这三个字段。1008 维 `state_normalized` 是从这两个 `FighterState` 里
特征工程出来的（`6 块 × 168 维`：前 3 块我方、后 3 块对手）。

## 3. `FighterState` —— 51 个字段（`type` 是 protobuf 字段类型编号）

| # | 字段 | 类型 | 说明 |
|---|---|---|---|
| 1 | `char_id` | int32 | 角色 ID（佐助 90464 / 忍战带土 90114 / 暴怒带土 90110） |
| 2 | `pos` | **Vector3** | 世界坐标（本项目已自测出等价物） |
| 3 | `distance_x` | float | 横向距离 |
| 4 | `distance_z` | float | 纵向距离 |
| 5 | `dir` | int32 | 朝向 |
| 6–9 | `distance_from_{left,right,top,bottom}` | float | 到场地四边的距离（**这就是「板边」的精确值**） |
| 12 | `hp` | **int64** | 血量（满血 `3105960`，与本项目自测常数一致） |
| 13 | `mp` | int32 | 查克拉 / 能量 |
| 15 | `can_be_hit` | bool | 当前能否被打 |
| 17 | `is_free` | bool | 自由状态（可行动） |
| 18 | `is_liedown` | bool | 倒地 |
| 19 | `stun_frame` | uint32 | 硬直剩余帧 |
| 20 | `skill1_cd` | float | 一技能 CD 剩余 |
| 21 | `skill2_cd` | float | 二技能 CD 剩余 |
| 23 | `substitute_cd` | float | **替身 CD** |
| 28 | `item_skill_cd` | float | 密卷 CD |
| 29 | `psy_skill_left` | uint32 | 通灵剩余次数 |
| 30 | `psy_skill_cd` | float | 通灵 CD |
| 31 | `available_frame_input` | enum[] | 当前可用的输入位（**动作掩码的官方版本**） |
| 32 | `last_frame_input` | enum[] | 上一帧的输入位 |
| 33 | `buff_infos` | **BuffInfo[]** | buff 列表（`buff_id`） |
| 34 | `element_infos` | **ElementInfo[]** | 场上的元素/弹道（`element_id` / `pos` / `speed` / `hit_box`） |
| 36 | `hit_infos` | **HitInfo[]** | 命中记录（`damage` / `source_skill_id` / `source_id`） |
| 37 | `hit_combo_num` | int32 | 连击数 |
| 38 | `vt_level` | uint32 | ？等级 |
| 39 | `cur_skill` | **SkillInfo** | 当前技能（见下） |
| 40 | `fight_special_time_remain` | float | 战斗特殊时间剩余 |
| 41–43 | `skill{1,2,3}_special_time_remain` | float | 各技能特殊时间剩余 |
| 44 | `item_skill_left` | uint32 | 密卷剩余次数 |
| 45–47 | `skill{1,2,3}_skill_left` | uint32 | 各技能剩余次数 |
| 48 | `can_be_caught` | bool | 可被抓取 |
| 49 | `can_be_move` | bool | 可移动 |
| **50** | **`be_hit_boxes`** | **HitBox[]** | **受击框（9 槽位判定的载体）** |
| **51** | **`hit_boxes`** | **HitBox[]** | **攻击判定框** |
| 52 | `hold_flag` | int64 | 长按标记 |
| 53–57 | `skill{1,2,3,C,D}_name` | string | 技能名（游戏内 ID 字符串） |
| 58 | `protection_level` | int32 | **扫地保护等级**（与 `docs/NINJA_NUMBERS.md` 的绿/黄/红保对应） |
| 59–61 | `skill{1,2,3}_panel_part_count` | int32 | 技能面板段数 |

### 子结构

```protobuf
message Vector3 { float x = 1; float y = 2; float z = 3; }

message HitBox {                    // 一个「八方体」用两个对角点表示
    Vector3 octant_1st = 1;
    Vector3 octant_7th = 2;
}

message SkillInfo {                 // 14 字段，帧级信息
    int32  skillID = 1;  int32 actionID = 2;  int32 attackType = 3;
    int32  mp_cost = 6;  float dmg_rate = 8;  int32 dmg_value = 9;
    uint32 cur_frame = 10;            // 当前帧
    uint32 frame_stage = 11;          // 当前阶段（前摇/判定/收招）
    uint32 remain_frame_in_stage = 12;// 本阶段剩余帧
    uint32 total_frame_stage_num = 13;// 总阶段数
    string motion_name = 14;          // 动画名，如 "attack_106"
    uint32 total_motion_num = 15;
    int32  vkey_virgation = 16;  int32[] vkey_virgation_listening = 17;
}

message ElementInfo { string element_id = 1; Vector3 pos = 2; Vector3 speed = 3; HitBox hit_box = 4; }
message HitInfo  { float damage = 1; bool is_from_element = 2; int32 source_skill_id = 3; int32 source_id = 4; }
message BuffInfo { int64 buff_id = 1; }
```

### `EpisodeStartData`（25 字段，含全部可调参数）

```protobuf
message EpisodeStartData {
    float  round_time = 1;            int32 p1_char_id = 2;   int32 p2_char_id = 3;
    int32  main_view_agent_side = 4;  int64 p1_friend_id = 5; int64 p2_friend_id = 6;
    int32  p1_general_id = 7;         int32 p2_general_id = 8;
    int32  state_delay_frames = 9;    float fight_action_proba = 10;
    string model_path = 11;           int32 play_mode = 12;    int32 predict_freq = 13;
    int32  skill_delay_frame = 14;    int32 psy_item_delay_frame = 15;
    int32  substitute_delay_frame = 16;
    float  friend_fight_back_prob = 17;  float aoyi_fight_back_prob = 18;
    int32  start_pattern = 19;        float fight_miss_prob = 20;
    float  observe_bias = 21;         float additional_movement_prob = 22;
    int32[] ban_psy = 23;             bool  is_final_episode = 24;
    bool   use_multi_style = 25;
}
```

**`state_delay_frames` / `predict_freq` / `skill_delay_frame` / `observe_bias` /
`fight_miss_prob` 直接给出了官方 AI 的下发节奏与噪声模型** —— 这是调我们自己的
决策频率与延迟补偿时的权威参考，不用再试。

## 4. 导出符号（`libLocalAIService.so`，命名空间 `avatarai`）

```
Local_AI_Service_Init      0xda030   Local_AI_Service_Release    0xda420
CreateEpisode              0xda5f8   DestroyEpisode              0xda704
CreateAgent                0xda810   DestroyAgent                0xda920
Inference                  0xdaa30   ★ 唯一推理出口（size 280）
SendState                  0xdab48   SyncSendAllData             0xdac58
GetAction                  0xdad5c   Update                      0xdae6c
SyncUpdate                 0xdaf6c   SendEvent                   0xdb070
GetEventMsg                0xdb178   GetRestartMsg               0xdb280
```

C++ 类型：`avatarai::{Episode, RunPipeline, ModelPredictor, StateBuilder,
StateBuilderCasual, StateBuilderHumanLike, PostAction_EngineCpp,
PostActionMask_EngineCpp, PostKaiJu_EngineCpp, PostKaiJu_EngineLua,
RunHandler, AFRunHandler, AFRunHandlerV2, AFSDKExtConf}`。Lua / C++ 双引擎共存。

## 5. 工具

| 脚本 | 用途 |
|---|---|
| `runtime/proto_find.py` | `--find` 按 `hp` varint 字节模式扫内存；`--parse 0xADDR`；`--schema [Msg]` 打印消息定义 |
| `runtime/proto_dump.py` | 把命中的记录**递归**展开成可读 dict（Vector3 / HitBox / SkillInfo 全部摊平） |
| `runtime/proto_live.py` | 两读比对判「活 / 陈旧」 |
| `runtime/proto_battle.py` | **实战用**：三读两比（防内存抖动误判）+ 必须能解出 `FighterState`，轮询直到抓到活缓冲，落盘 `models/nn/live_state_<ts>.jsonl` |

### 已验证的部分（训练场，pid 2032）

`proto_find --find` 命中 29 条，`proto_dump --addr 0x75a95ad74ce2` 解出：

```json
{"hp": 3105960, "mp": 4, "can_be_hit": true, "is_free": true,
 "skill1_cd": 4.0, "skill2_cd": 7.0, "psy_skill_left": 3,
 "available_frame_input": [1,0,2,3,11,102,104,103],
 "buff_infos": [{"buff_id":1190001},{"buff_id":9310454},{"buff_id":2019001},{"buff_id":2019002},{"buff_id":9006001}],
 "cur_skill": {"skillID":900600101,"actionID":4,"dmg_rate":0.132,"cur_frame":10,
               "frame_stage":5,"remain_frame_in_stage":32,"total_frame_stage_num":8,
               "motion_name":"attack_106","total_motion_num":10},
 "be_hit_boxes": [{"octant_1st":{"x":-7.1438,"y":1.0,"z":0.25},"octant_7th":{"x":-8.2438}},
                  {"octant_1st":{"x":-7.6438,"y":2.1,"z":0.25},"octant_7th":{"x":-8.3338,"y":1.0}},
                  {"octant_1st":{"x":-7.7438,"y":2.45,"z":0.25},"octant_7th":{"x":-8.1438,"y":2.0}}],
 "skill1_name":"9006005","skill2_name":"9006006","skill3_name":"9006004"}
```

→ **`be_hit_boxes` 真的能解出坐标**，这就是从 2026-11-05 起一直想找的「判定框」。
注意三点：①`octant_7th` 里缺的 `y`/`z` 是 protobuf 默认值 0（**不是缺失**，
protobuf3 不序列化零值）；②同一个角色有 3 个受击框（头/身/腿），不是 9 个
——「9 槽位」是 9 个**技能各自的攻击框**，在 `hit_boxes` 里，随 `cur_skill` 变；
③这些框的坐标已经是世界坐标，和 `pos` 同一参考系。

### 尚未验证的部分

训练场里这 29 条**全是陈旧副本**（走位 / 召唤 / 打掉 11% 血，29 个地址一个字节都不变），
同一个 `mp4 + can_be_hit + is_free` 模式另外扫到 18 条数组式记录（间隔 `0x380`，
`hp` 为空）——都说明训练场跑的是脚本木桩，`libLocalAIService` 没有每帧序列化。

**活缓冲只在实战（训练教官）里**，与 `nn_hook.py --find` 训练场 0 命中 / 实战 63 命中
是同一个原因。已在实战里跑 `proto_battle.py`，第一次三读判据抓到一个「会变」的候选，
但后续复读全是 `0x00`（分配抖动），已把判据改成「三读两比 + 必须能解出 FighterState」。

## 6. 这套 schema 换来了什么

| 原来的做法 | 现在的做法 |
|---|---|
| 血量：常数 `3105960` + 结构指纹 + 比例链，1.4 ms | `hp`（int64） |
| 奥义点：`mem = orbs + 5` 编码，七点链定位，2 分钟重定位 | `mp`（int32） |
| 技能 CD：训练场不消耗 → 只能事件估值 | `skill1_cd/skill2_cd/substitute_cd/item_skill_cd`（**float 秒**） |
| 坐标：撞墙法 + 召唤裁决，每局重定位 | `pos`（Vector3） |
| 判定框：`HITBOX_R=0.22` 估算 | `be_hit_boxes` / `hit_boxes`（真实八方体） |
| 保护等级：只查到「黄保 ~55 万 / 红保 186 万」文档值 | `protection_level`（运行时值） |
| 硬直 / 状态机：协议 3 从未跑过 | `stun_frame` / `can_be_hit` / `can_be_caught` / `can_be_move` / `is_liedown` / `is_free` |
| 动作掩码：自己按射程+CD 估 | `available_frame_input`（官方输入位） |
| 弹道：完全没有 | `element_infos[]`（位置+速度+判定框） |

## 7. 下一步

1. 实战里跑通 `proto_battle.py` 拿到活 `AgentInferState` → `self_state` / `oppo_state` 双份一次到手。
2. 把 `FighterState` 的真实字段接进 `runtime/obs_contract.py`（现在 34 维 = 24 + 10 个 CD 就绪位），
   先做 `obs2 = 24 维 + CD 剩余秒 + 保护等级 + 硬直帧 + 命中框相对位置`。
3. `available_frame_input` 直接替代 `action_mask()` 的手写射程门。
