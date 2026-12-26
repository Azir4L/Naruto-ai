# 判定框真值表已拿到（2026-11-09 夜）

## 一句话结论

**技能判定框在内存里是明文的，而且能全量导出。** `AnimationBoxData` 的
`attack_pos / attack_size / hurt_pos0..2 / hurt_size0..2` 是 **Q32.32 定点**（和
`KHTransform.m_position` 同一编码），`klass_index` + `nrtclass` 能枚举全部实例。
本轮导出 `models/box_table.json`：**200 个 box 对象，185 个非空，去重后 22 种攻击框**。

这推翻了 `docs/HITBOX_CD_STATUS.md` 里「判定框在训练场不可用」的结论 —— 之前失败是因为
**从 actor 顺指针只看得到对象池里那一个恒 0 的槽**，改成按 klass 全量枚举就有了。

## 怎么拿到的（三步，都可复现）

```powershell
cd naruto-ai\runtime
py -u box_table.py          # 枚举 + 落盘 models/box_table.json
```

1. `klass_index.fields("AnimationBoxData")` 拿到 12 条字段表：
   `+0x10 attack_pos / +0x40 attack_size / +0x70 weapon_pos / +0xa0 weapon_size /
    +0xd0 hurt_pos0 / +0x100 hurt_size0 / +0x130 hurt_pos1 / +0x160 hurt_size1 /
    +0x190 hurt_pos2 / +0x1c0 hurt_size2 / +0x1f0 AttackBoxList / +0x1f8 boxMask`
   —— 字段间距全是 `0x30 = 3 × 16`，**这是 Q32.32 三元组的签名**（每分量 8 字节值 + 8 字节标志）。
2. `nrtclass --class AnimationBoxData --limit 200` 枚举全部实例（秒级，不扫内存）。
3. 逐实例按 `int64 / 2^32` 解三元组。

## 拿到的数据（`models/box_table.json`）

非空攻击框去重 22 种，按出现次数：

| attack_pos | attack_size | 次数 |
|---|---|---|
| (-0.5, -0.5, 0.0) | (7.5, 5.0, 0.5) | 10 |
| (-1.0, -0.1, 0.0) | (2.4, 1.5, 0.5) | 8 |
| (-0.5, -0.5, 0.0) | (4.5, 3.0, 0.5) | 4 |
| (-1.8, -0.1, 0.0) | (4.0, 3.0, 0.55) | 3 |
| (-2.5, -3.0, 0.0) | (9.5, 7.0, 0.55) | 3 |
| (-2.5, -2.5, 0.0) | (5.0, 5.0, 2.0) | 2 |
| (-6.0, -0.5, 0.0) | (12.0, 8.0, 1.1) | 2 |
| (-1.6, -0.1, 0.0) | (6.3, 3.1, 0.4) | 1 |
| (-4.0, -4.0, 0.0) | (8.0, 8.0, 2.0) | 1 |
| (-4.0, -4.0, 0.0) | (8.0, 8.0, 5.0) | 1 |
| (-1.0, -1.0, 0.0) | (10.0, 10.0, 1.1) | 1 |

受击框（`hurt_pos0/size0`）也全是合理数值：
```
pos(-0.19,0,0) size(1.11,0.50,0.25)     pos(-0.48,0,0) size(0.97,0.77,0.25)
pos(-0.84,0,0) size(1.27,0.45,0.25)     pos(-0.28,0,0) size(1.10,0.39,0.25)
...
```
**受击框 size 的 y 分量在 0.28~0.99、z 恒 0.25** —— 与「角色站立时身体是一个约 1.0×0.5×0.25 的盒子」吻合。

## 重要限制（诚实标注）

- **这些是「静态定义」，不是「当前帧激活值」**：`_q173.py` 静置 3 s 前后 120 个实例
  **0 个变化**；按 idx 10/11/12 出招后 0.5 s 内也是 **0 个变化**。
  所以它们是资源包里逐动画帧的模板表，运行时由 `KHColliderCom` 挑一个来用。
- **还没建立 box ↔ skillID 的映射**：box 对象和 `SkillModel` 不在同一段连续内存，
  靠地址邻近推断不成立。要继续做需要找 `SkillModel → 动画clip → AnimationBoxData[]` 的引用链。
- 因此**现在还不能替代 `range_cal.json` 的射程标定**，但已经可以：
  ① 用「同类 box 的 size 分布」校验 `HIT_RANGE` 类常数是否量级正确；
  ② 把 22 种攻击框的 x 跨度（2.4~12.0）当作候选射程池，与实测值对表。

## 顺带拿到的两条负结果（勿重走）

1. **`SkillModel.m_defaultCdTime / m_tssCDTimes` 是 `KHTssSdtIntSlot` 指针，不是数值**
   （head = `klass, 0, 另一个对象指针, 0`）。`m_modifyCdTime` 多数为 0。
   → 技能剩余 CD **不在这两个字段里**，本轮仍未找到。
2. **`SkillModel` 的 24 个实例里，按 idx 10/11/12 出招后只有 `skillID=902481001`
   的 `m_modifyCdTime` 指针变了** —— 那是「技能槽配置」对象（aid=47），不是我们放的那三招。
   → 训练场的 HUD 三键与 `SkillModel.skillID` 的对应关系还没解出来（可能是按 actionID
   37/38/39 索引的另一套对象，本轮没继续追）。

## 其余路线也顺手证伪了

- **按 klass 从 Python 侧全堆扫是行不通的**：匿名 rw 段 57 个 / 1942 MB，
  nrtread 实测吞吐从 70 MB/s 掉到 **2.7 MB/s**（402 MB 的段读了 150 s），
  一轮要 10 分钟以上。`box_hunt.py` 已改成 numpy 向量化，但吞吐瓶颈在设备侧。
  **结论：枚举实例一律走 `nrtclass`（秒级），不要自己扫。**
- **`nrtclass --class AnimationBoxData` 也有 `--top N` 不影响 `[class] SELECT` 的老问题**，
  但对这个类没影响（只有 1 个候选）。

## 环境

- 游戏 pid **3988**，训练场 宇佐佐助[侠隐江湖] vs 迪达拉[秽土转生]。
- `models/transform.json` / `models/hp_side.json` / `models/klass_index.json` 全部有效。
- `long1` 长采已完成：**10,611 步 / 16 局 / 165 命中 / 11.29 总伤害**，文件
  `.cap/teach-1109-220846-long1.jsonl`（15.7 MB）。这是第一条真正超过 1 万帧的采集中段。
