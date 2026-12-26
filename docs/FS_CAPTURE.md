# 官方 FighterState 采集链路（可复核）

> 2026-11-07 00:10 写。记录「从内存里把官方 51 字段真值采成可训练数据」这条链路的
> 全部关键事实、踩过的坑、以及每一步的实测数字。后来者照这个文档能独立复现。

## 0. 为什么这条路值得走

我们自己的观测契约 `runtime/obs_contract.py`（24 / 34 / 35 维）里每一维都是**猜**出来的：

| 维度 | 自测方法 | 代价 |
|---|---|---|
| 血量 | 满血常数 `3105960` + 结构指纹筛 30 个 .so 常量池副本 | 数天 |
| 奥义点 | `mem = orbs + 5` 编码（17 条路线失败后才发现） | 数天 |
| CD | **训练场测不出来**，只能事件估值 | 未解 |
| 坐标 | 撞墙法 + A/B/C 裁决，18 版判据几乎全灭 | 五天 |
| 判定框 | 完全没拿到 | 未解 |

官方 `.rodata` 里内嵌明文 `FileDescriptorProto`（`libLocalAIService.so`，
`off 0x439c00 / size 231392`，`0x43d180` 起 72 个消息定义），导出成
`models/nn/state_schema.json` 之后，上面这些**全部变成直读**。

## 1. 三层定位漏斗（从 40 秒压到 2.5 秒）

上一版扫全进程 2458 MB 要 40 秒，一局都打完了还没定位到。现在分三级：

### 第 0 级：64 KB 块差分

热段 `0x7c0d819b8000 - 0x7c0d82acb000`（17 MB = 274 个 64 KB 块），
拍两下差分，只保留「有字节变了」的脏块。

```
[fast] 块差分：274 块 / 1.4s → 脏块 20~30
```

**为什么必须是 17 MB 这个热段**：历史上两次成功命中都在其中
（`0x7c0d8246453c` 采到 1196 帧、`0x7c0d820b1647` 采到 50 帧）。
扫整个 `0x7c0d*` 区（477 MB / 7628 块）要 14 秒，等不起。
`segs_hot(strict=True)` 只返回这一段，换局段布局变了才退回最大 3 段。

### 第 1 级：只找**消息起点**，不找 hp 字段

`FighterState` 的 schema 里 `field 1 = char_id (int32)`、`field 2 = pos (message)`，
所以每条消息都以

```
08 <varint char_id> 12 <len> ...
```

开头。`msg_starts(buf, base)` 直接扫这个三字节模式，命中消息起点。

**这一步是性能关键**：直接解起点得到 31 个字段，不需要 `dec_wide` 的
1400 次偏移试解（那要 9 ms/候选 × 200 候选 = 1.8 s）。

**踩过的坑**：首版把 `cid_max` 设成 `200000`，结果「块内消息起点 0 个」。
原因是 `char_id` 是**资源 ID**（实测 `90211001 / 90110001 / 90024001 / 90464`），
不是 0~2000 的槽位号。改成 `cid_max=2**32`、varint 移位上限 `sh > 35` 后命中。
用历史成功地址 `0x7c0d819c5908` 反向验证：`块内消息起点 2 个，已知地址在其中: True`。

### 第 2 级：轮转字段级甄别

对候选轮转 N 拍，比较 `PL.sig(d)`（字段压成可比较签名）。
**必须比字段，不能比字节** —— 「字节在变」的对象里有一半是解出值恒定的假活体
（实测选中「变 493 字节」的对象，50 帧 hp/cd 全不变）。

## 2. 64 KB 对齐读（每帧 44 ms → 2.2 ms）

`nrtread.block_bin` 按块大小实测（pid 2187，同一 TCP 连接）：

```
  300 B  →  37.8 ms  (0.0 MB/s)
 2600 B  →  44.3 ms  (0.1 MB/s)
 16 KB   →  44.1 ms  (0.4 MB/s)
 64 KB   →   1.6 ms  (40.1 MB/s)   ← 拐点
256 KB   →   4.1 ms  (60.7 MB/s)
```

**小于 64 KB 的读全部被约 40 ms 的固定开销吃掉。** 之前「每帧 44 ms 不是
解码慢，是读得太小」——把 `read_pad()` 对齐到 64 KB 之后，`dec_fast` 实测
30 次平均 **2.2 ms**，采集上限从 8 Hz 变成 200+ Hz。

## 3. 官方坐标真值（不用再自己测）

`FighterState` 的 `distance_from_*` 满足几何恒等式：

```
distance_from_left + distance_from_right = 15.5000   恒定（场地宽）
distance_from_top  + distance_from_bottom = 2.7764 ~ 3.1364（纵深）
```

`15.5 / 2 = 7.75`，与撞墙法实测的 `|x| ≤ 7.743` 吻合。
实测 `fs_235831.jsonl`：**左+右=15.5 通过 555 帧、失败 0 帧**。

于是坐标一律这样算（见 `runtime/fs_obs.py:_uv_of`）：

```
u = distance_from_left - 15.5/2
v = distance_from_bottom - (top+bottom)/2
```

**不要**用 `distance_x/z` 或 `pos` 自算 —— 那两个在 dump 里有时缺席，
而 `from_left/right/top/bottom` 实测每帧都齐。

## 4. 成对采集（3v3 的直接后果）

训练教官是 3v3，局内换人 → **一场比赛里会出现 6 个不同的 `char_id`**：

```
char_id=90211001  810 帧  hp 12820~2937499
char_id=90110001  205 帧  hp 1751871~3105960
char_id=90024001  236 帧  mp 恒为 2（训练教官专用）
```

只跟一个地址采到的是「某一个角色的一段」，配不成对。而官方 AI 的输入是
`AgentInferState{time_left, self_state, oppo_state}` —— **必须成对**。

`runtime/proto_fast.py:find_all_live()` 找**所有**活对象（`min_fields=20`、
`min_moved=2`），`runtime/proto_pair.py` 每拍做配对决策：

- 判据：**`distance_from_left` 的滑动方差大的那个是我方**（我方在跑动，
  站着挨打的木桩方差小）。实测 `L` 跨度 `-0.25 ~ 15.25`，区分度足够。
- 守卫：两边的 `(skill1_name, skill2_name, skill3_name)` 三连不能相同
  （同一对象被解成两份时跳过）。

## 5. 地址会平移，必须持续重锚

**这不是「回合切换才换地址」**（用户 m34241 的猜测方向对但机制不同）：
同一局内 20 秒就会漂，每帧重新序列化时起点会前后移动几个字节。

```
[wait] 平移 0x7c0d81c0d608 → 0x7c0d81c0d73c (31 字段)
[wait] 平移 0x7c0d81c0d73c → 0x7c0d81c0d608 (31 字段)
```

`dec_wide_fast(back=0x1000, span=0x6000, scan=0x2000)` 在 ±4 KB 内重找。
每 4 秒或连续 2 拍解不出就触发。**只在连续 3 次重定位都失败时才判战斗结束** ——
上一版一失败就退出，只采到 15 帧。

## 6. 实测采集结果

### `models/nn/fs_235831.jsonl`（单侧，3 局）

```
总帧 1328   每局: ep0=4 / ep1=424 / ep2=900
左+右=15.5 通过 555 失败 0
hp 有效 1315  唯一值 120  （真的在掉血）
char_id 90211001 810 帧 / 90110001 205 / 90024001 236
```

### `models/nn/cap_225048.jsonl`（更早，单侧 1196 帧）

23 个字段真变过：`hp 40 种 / stun_frame 18 / substitute_cd 16 /
item_skill_cd 16 / skill2_cd 13 / skill1_cd 11 / hit_combo_num 10 /
distance_from_top 13 / cur_skill_nested 7 / mp 4 / n_be_hit_boxes 4`。

## 7. 已知未解 / 下一步

1. **`dec_fast` 从已知起点解时字段数会退化**（2~5 字段），因为起点每帧平移。
   现在靠 `dec_wide_fast` 持续重锚解决，但那是 9 ms/次。
   更好的是让 `find_all_live` 返回的起点带一帧的时间戳，下一拍只在小窗口内校验。
2. **`char_id` 的资源 ID → 忍者名的映射还没建全**。已知
   `90464=侠隐佐助 / 90114=忍战带土 / 90110=暴怒带土`（来自 `docs/NINJA_NUMBERS.md`），
   但实战里出现的 `90211001 / 90110001 / 90024001` 是训练教官侧的 ID。
3. **判定框语义已破译但未用于训练**：`HitBox{octant_1st, octant_7th}` = 两个对角
   八分体（`proto_dump` 实测 x 跨度 0.85~0.3 身位）。这就是「9 槽位判定框」的
   真实数据结构。
4. **`be_hit_boxes` 与「替身原地 vs 换位」的关系**（用户 m33044 规则）待验证。

## 8. 相关文件

```
runtime/proto_fast.py     read_pad / dec_fast / dec_wide_fast / msg_starts /
                          segs_hot / probe / find_all_live / flat / SCALARS
runtime/proto_pair.py     成对采集（蹲守 + 分边 + 直接产出 obs）
runtime/proto_wait.py     单侧采集（蹲守 + 连续多局）
runtime/proto_cap.py      早期版本（reanchor / pick_live）
runtime/fs_obs.py         官方 39 维观测构造 + check
runtime/proto_dump.py     schema 解码器（可 import）
models/nn/state_schema.json   72 个消息定义（从 .so 的 .rodata 导出）
```
