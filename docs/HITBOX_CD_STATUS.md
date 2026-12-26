# 判定框与技能 CD：三次定位尝试的完整记录（2026-11-09）

目标（用户 m20220 / m20302 / m39355）：
1. 内存里找**判定框**（受击框 hitbox / 攻击框 attackbox），用于精确命中判定。
2. 找**技能 CD / 对方替身 CD**（官方 `FighterState` 说 `skill1_cd#20`、
   `substitute_cd#23`，但要落到具体对象上）。

**一句话结论**：判定框在 `KHColliderCom` 里字段齐全但**训练场拿不到实时值**
（木桩的攻击框恒空、AABB 恒 0）；技能 CD **不在 `PlayerModel` / `SkillModel` /
`KHPlayerVKeyComponent` 的任何字段里**，`PlayerModel +0x5a0/+0x5b0` 是
**actionID 镜像**（正结果，已可用于采集）。

---

## 一、前置：怎么定位到 `KHColliderCom`

`KHPlayerActor` 的组件链（`il2obj.kname` 一路验证类名）：

```
+0x070  m_actorData       -> ActorData                （逻辑资源/偏移，坐标不在这）
+0x2B0  (KHActor 继承)     -> KHColliderCom            ← 判定框组件
+0x298  (KHActor 继承)     -> KHMotionComponent
+0x2A0  (KHActor 继承)     -> KHMoveComponent
+0x388  m_playerModel     -> PlayerModel              （保护值/敌方CD开关在这）
+0x390  m_playerActionCom -> KHPlayerActionComponent  （动作状态机）
+0x398  m_playerDamageCom -> KHPlayerDamageComponent
+0x3A0  m_playerVKeyCom   -> KHPlayerVKeyComponent
+0x3A8  m_statusCom       -> KHStatusComponent
```

类布局事实（`docs/COORD_Q32.md` 已定，这里复用）：
`Klass+0x10 -> char* name`（要再解一层）、`+0x80 -> FieldInfo[]`（32 B/条）。

---

## 二、`KHColliderCom` 的 20 个字段（`runtime/klass_index.py` 读出）

```
klass = 0x78ad22523700
+0x0038  m_attackPos                 +0x0068  m_attackSize
+0x0098  m_attackBoxes    (List)     +0x00a0  m_weaponPos
+0x00d0  m_weaponSize                +0x0100  m_hurtPos0
+0x0118  m_hurtSize0                 +0x0130  m_hurtPos1
+0x0148  m_hurtSize1                 +0x0160  m_hurtPos2
+0x0178  m_hurtSize2                 +0x0190  m_enabledHurtRect_checksum_replace
+0x0198  m_hurtAreaOffset            +0x01c8  m_lastAnimationBoxData
+0x01d0  m_frameEndAnimBoxData       +0x01d8  m_animationOffsetPointData
+0x01e0  m_hasNewBoxData             +0x01f0  m_needUpdateAABB
+0x01f8  m_aabbs          (List)
```

### 实测取值（双方面对面站着）
```
m_attackPos / m_attackSize / m_weaponPos / m_weaponSize  = i32 0
m_hurtPos0 = -551910137      m_hurtSize0 = -782690873     ← 垃圾
m_attackBoxes  -> List`1  size = 0                        ← 恒空
m_aabbs        -> List`1  size = 3
m_hasNewBoxData = 0    m_needUpdateAABB = 1    m_enabledHurtRect = 1
m_lastAnimationBoxData -> AnimationBoxData（地址每拍都在变 = 池化对象）
```

### 为什么 `m_hurtPos*` 是垃圾
`kname` 确认对象是 `KHColliderCom`、字段表也是这套名字，但值是
`-551910137`（当成 i32）/ `-87710542218657792.0`（当成 f64）这种常量，
且**双方向完全一致**。判据：它不随角色移动、不随出招变化 →
**是未初始化的共享缓冲，不是本帧判定框**。

---

## 三、`AnimationBoxData` 的 12 个字段（池化对象，但全部为 0）

```
klass = 0x78ad2229e1e0
+0x0010 attack_pos    +0x0040 attack_size    +0x0070 weapon_pos    +0x00a0 weapon_size
+0x00d0 hurt_pos0     +0x0100 hurt_size0     +0x0130 hurt_pos1     +0x0160 hurt_size1
+0x0190 hurt_pos2     +0x01c0 hurt_size2     +0x01f0 AttackBoxList +0x01f8 boxMask
```
实测（`runtime/_hit3.py`）：除 `boxMask = -1`、`AttackBoxList` 是 `List` 以外，
**所有 pos/size 全是 0**。`m_lastAnimationBoxData` 与 `m_frameEndAnimBoxData`
指向同一地址（说明当前无动画框数据）。

---

## 四、`AABB` 的 13 个字段 + 元素是指针（第三轮的新发现）

```
klass = 0x78ad227c4110
+0x0010 m_center     +0x0040 m_size       +0x0070 m_halfSizeX   +0x0080 m_halfSizeY
+0x0090 m_p0         +0x00c0 m_p1         +0x00f0 m_p2          +0x0120 m_p3
+0x0150 m_axis0      +0x0180 m_axis1      +0x01b0 m_minZ        +0x01c0 m_maxZ
+0x01d0 m_isNeedCollision
```

两个硬线索：
1. **字段间距全是 0x30**（`m_center 0x10 / m_size 0x40 / m_p0 0x90`）——
   而 `KHTransform.m_position` 的 Q32.32 每分量占 16 字节 →
   **3 × 16 = 0x30，AABB 的 Vector3 也是 Q32.32 三元组**。
2. `AABB[]` 的第 0 个「元素」按 u64 读出来是 `132681204387840`，
   **正好等于 `m_lastAnimationBoxData` 的地址** → **数组元素是 8 字节指针**
   （AABB 是 class 不是 struct，`AABB[]` 是引用数组）。

### 按这两条重解后的结果
```
[self] 4 个指针，全部 center=(0,0,0) size=(0,0,0) m_isNeedCollision=0
[opp]  4 个指针，全部 center=(0,0,0) size=(0,0,0) m_isNeedCollision=0
发 skill3（有位移）后逐拍 12 次采样：center/size 恒 (0,0,0)
```
→ **AABB 在训练场始终未激活**（`m_isNeedCollision = 0`）。

## 五、决定性实验：打开 `SW_ENEMY_ATK` 让木桩真出手
`runtime/_hit5.py` A 段：`P.set_switch(P.SW_ENEMY_ATK, True)` → `HUD_RESET` →
0.12 s × 60 拍轮询 `m_attackBoxes` 的 size。

```
7.2 s 内 attackBoxes 非空的拍数 = 0 / 60
```

→ **木桩即使「开了敌方攻击」，`m_attackBoxes` 仍恒空**。
两种可能：①训练场的木桩 AI 不走 `AttackBox` 路径（直接用技能表判定）；
②攻击框只在「攻击判定帧」的极短窗口内非空，0.12 s 采样会漏。
**无论哪种，判定框在训练场不可用作观测。**

### 结论（判定框线到此收口）
- 字段、类型、布局**全部拿到了**（`docs/HITBOX_MEMORY.md` 里的三张表可作参考）。
- 但训练场拿不到实时值：`m_hurtPos*` 是未初始化缓冲、`m_attackBoxes` 恒空、
  `m_aabbs` 全 0 且 `m_isNeedCollision=0`。
- 要在实战拿，需满足：① 有真人对打 ② 采样率 ≥ 60 Hz（判定帧通常 2~4 帧）。
  单挑决斗场已判死（`docs/DUEL_FEASIBILITY.md`），所以这条线**只能在换 ARM
  原生环境后重启**。

---

## 六、技能 CD：三次定位全空，但顺手挖到一条正结果

### 尝试 1：`SkillModel`（81 字段）
```
klass = 0x78ad231ff200
+0x001c skillID_checksum_replace   +0x0020 actionID_checksum_replace
+0x00a0 IsCDProlong_checksum_replace  +0x00a4 ProLongPeriod_checksum_replace
+0x00a8 CDProlongTickRate_checksum_replace  +0x00ac CDProlongTickIndex_checksum_replace
+0x00f0 useTimes_checksum_replace  +0x0108 m_ownerClock
+0x0128 m_isIgnoreCD_checksum_replace
```
→ 只有「CD 延长」的**配置**（`ProLongPeriod`/`TickRate`），**没有剩余 CD**。
`m_ownerClock` 是时钟对象（+0x108），不是数值。

### 尝试 2：`KHPlayerVKeyComponent`（17 字段清洗后）
只剩 `+0x01d8 m_CacheTimes`。发 skill1 前后 62 个 8 字节槽 **全部不变**
（`runtime/_hit5.py` B 段 `vkeyCom 变化槽 0 个`）。

### 尝试 3：`PlayerModel` 全量差分（312 个 8 字节槽）
发一次 skill1，只有 **两个槽**变化：
```
+0x05a0  0x600000000 -> 0x400000000     (hi: 6 -> 4)
+0x05b0  0x100000006 -> 0x100000004     (hi=1 固定，lo: 6 -> 4)
```
两边字段表里**没有任何字段名落在 0x5a0/0x5b0 上**（说明是 padding 或被合并进
更大结构体的内部字段）。

### ★ 决定性：它其实是 actionID 镜像
`runtime/_hit6.py` 逐招实测（每招发一次，0.5 s × 40 采样 20 s）：
```
基线       0x5a0=(4,0)   0x5b0=(1,4)
skill1     0x5a0=(0,38)  → (38,4) → (4,0)      0x5b0=(1,0) → (1,38) → (1,4)
skill2     0x5a0=(0,37)  → (37,0)              0x5b0=(1,0) → (1,37)
skill3     0x5a0=(0,39)  → (39,4) → (4,0)      0x5b0=(1,0) → (1,39) → (1,4)
```
**38 / 37 / 39 与 `models/action_ids.json` 标定的 skill1/skill2/skill3
actionID 完全一致**，而 4 = 普攻（`attack/c1a/c2a/c3a` 都是 4）。

→ **`PlayerModel +0x5a0` = `(prevActionID<<32 | curActionID)`，
`+0x5b0` = `(1<<32 | curActionID)`**（hi 恒 1，用途未知，可能是「本拍有动作」标志）。

### 这条正结果有什么用
采集器现在要拿「上一拍/这一拍是什么动作」需要：
`actor -> +0x390 actionCom -> +0x38 m_currentAction -> +0x4c actionID`（4 次读）
或 `+0x40 m_prevAction` 再来一遍（8 次读）。

用 `PlayerModel +0x5a0` 只需 **一次 8 字节读**就同时拿到 prev 与 cur，
`read_fast` 式批量读可以把「动作观测」纳入同一批 RPC。

**注意**：它只能区分到 actionID 粒度（4/37/38/39/40/41），
`attack/c1a/c2a/c3a` 都是 4，**不能替代我们自己的 27 维动作标签**，
但可以用来**校验**「我下发的动作游戏是否真的执行了」——
这对审计采集链路（goal ①）很直接。

---

## 七、可复现脚本
```
runtime/_hit1.py   KHColliderCom / PlayerModel 字段表 + 实例取值
runtime/_hit2.py   m_attackBoxes(List) / m_aabbs(List) 解析 + 出招逐拍
runtime/_hit3.py   AnimationBoxData / AABB / AttackBox 字段表 + Q32.32 重解
runtime/_hit4.py   AABB 元素是指针的验证（center/size） + 出招逐拍
runtime/_hit5.py   A. 开 SW_ENEMY_ATK 找攻击框  B. PlayerModel 全量差分找 CD
runtime/_hit6.py   0x5a0/0x5b0 的 actionID 镜像判定
```

## 八、踩过的坑（勿重走）
1. **`AM.reader()` 与 `KI.reader()` 各开一个连接会互相抢** ——
   `nrtread` 是串行 accept，表现为「`actors()` 返回 0 个」。
   一次只用一条连接（`_hit6.py` 第一版就栽在这）。
2. 仓库里**没有** `rd.read_u64`（只有 `read_u32`/`read_i32`/`read_f32`）；
   读 u64 用 `il2obj.u64(rd, addr)`。
3. `KI.fields()` 返回的是 **`[(off, name), ...]` 列表**，不是 dict。
4. `il2obj.dump` 的签名是 `dump(addr, names=None, clean=True, max_off=0x400,
   verbose=True, rd=None)` —— 第一个参数是**地址**，不是 rd。
5. `List<T>` 布局：`+0x10 _items` / `+0x18 _size` / `+0x20 _version`；
   `T[]` 布局：`+0x18 length` / `+0x20 data`。

---

## 九、下一步（不在本文件范围）
- 判定框：等 ARM 原生环境（实战 + 60 Hz）。
- 技能 CD：`KHPlayerVKeyComponent` 已排除；剩下两个候选
  ① `SkillModel.m_ownerClock` 指向的时钟对象（可能是 tick 计数）
  ② `KHPlayerActionComponent.m_skillModel`（当前动作的 skill，实测为 NULL）
  ③ 官方 `FighterState` 是 AI 决策时的序列化结构，**不常驻**（已七连败）。
- 敌方 CD：`PlayerModel +0x09b0 enemyCDConfig = 0`（未配置），
  `+0x09b8 CanViewEnemyCD` 名字骗人 —— 它指向 `KHTssSdtIntSlot`（一个整数槽），
  不是布尔。**要读敌方 CD 只能走「动作观测 → 自己记」**，与我们的
  `models/cd_usage.json` 事件估值是同一思路。
