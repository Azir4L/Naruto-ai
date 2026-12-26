#!/usr/bin/env python
"""
nrt_actions.py —— 22 维动作空间的唯一定义

**全项目唯一契约**：设备侧 nrtact 的 do_index()、训练侧 bot_rule 的选动作、
推理侧 agent 的 argmax、模型输出的 policy 维度，全部以这里为准。

动作空间：
  0..7   摇杆 8 个方向（N NE E SE S SW W NW）—— 持续性，按住即持续移动
  8      静止（松开摇杆）
  9..16  单键（attack / skill1 / skill2 / skill3 / substitute / extra / summon / scroll）
  17..21 「划」式连招 —— 两个按钮在 120ms 内先后点击，游戏把它识别成派生技

关键认知（用户确认）：火影的「托/划」不是拖拽手势，而是**极短间隔内先后点两个按钮**。
所以连招在设备侧是一条长按序列，在策略层是一个独立动作索引。

连招语义（官方资料 + 实测间隔窗口 90~160ms，默认 120ms）：
  17  一技能→普攻   踏焰追云纵（踢火剑击飞 + 瞬移 + 天照）
  18  一技能→三技能 燎原十八拍（格挡架势）
  19  二技能→普攻   疾电穿云刺（位移扔雷剑钉地）
  20  二技能→三技能 飞鸟折白梅（高速位移上挑）
  21  三技能→普攻   双剑齐鸣（进入强化普攻）

-------------------------------------------------------------------------------
战斗逻辑：这是资源互换，不是灌伤害
-------------------------------------------------------------------------------
用户（2026-11-02）：「火影这游戏本质是资源互换，更多的是策略博弈而不是无脑灌伤，
                    但我觉得你可以先打磨基础连招，然后理解一下这游戏的战斗逻辑，
                    比如通灵密卷的使用」

所以下面除了原有的技能 CD / 能量，还记录每一种**资源**的真实语义。这些不是
凭感觉写的，是从官方技能资料 + 实测行为归纳出来的约束，直接决定什么动作
在什么时刻**值得**做：

  能量（紫条 chakra_self，0~0.92）
      随时间恢复、命中回能。二技能吃 0.45，是全场最贵的资源。
      → 能量充裕时用技能换血，能量见底时必须收缩、别硬碰。

  奥义点（4 格，chakra_opp 那排菱形是**对手**的；自己的在左下方）
      攒满 4 点才放真奥义。奥义点本质是「已经打出来的优势」，
      不是随时能用的按钮。
      → 攒点期间不要为了换血把连招浪费掉。

  替身（索引 13）
      受击瞬间脱身，是**防守资源**。用掉之后你就是裸的，对面一整套连招都能吃满。
      → 替身不该当攻击键按。它的价值在「被起手时」而不是「我起手时」。

  通灵（索引 14）
      召唤物出场（实测放出了自来也），有独立冷却，通常是**一次性的场面压制**。
      → 应该在能压住对手的位置用，而不是空放。

  密卷（索引 15）
      增益/控制类（实测「移动速度提升 10%」），冷却长。
      → 开打前或追击时用，属于节奏资源。

  查克拉/连招（17..21）
      派生技的伤害不在单次，而在**起手是否命中**。
      实测 `probe_cd_approach.py`：dist > 0.5 打不到，dist < 0.3 稳定命中。
      → 连招只在贴身时才有意义，远距离放纯属浪费资源。

一句话：**先保证「打得到」，再谈「用什么打」。** 这也是我们把「搜敌」做成
`hunt.py` 独立闭环、把它当作奖励信号而不是策略输出的原因。
"""
NUM_ACTIONS = 27

MOVE_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
STILL = 8
ATTACK, SKILL1, SKILL2, SKILL3, SUB, EXTRA, SUMMON, SCROLL = range(9, 17)
FIRST_COMBO = 17
FIRST_HOLD = 22          # ★ 22..26 长按派生（含三种奥义）

# ★ 2026-11-03 用户纠正（原文）：「飞鸟折白梅是三划二，燎原十八拍是一划二」
#   此前按攻略站写成 (SKILL2, SKILL3) 与 (SKILL1, SKILL3)，两处都错。
#   侠隐佐助的「二技能位」就是奥义键（官方 JSON 把雷剑三技放在 jnzs.ay 奥义槽），
#   所以 HUD 上的「二」= 我们的 SKILL2 槽（2035,993）。
COMBO_PAIRS = [
    (SKILL1, ATTACK),   # 17 一技能 → 普攻    踏焰追云纵
    (SKILL1, SKILL2),   # 18 一技能 → 二技能  燎原十八拍（一划二）
    (SKILL2, ATTACK),   # 19 二技能 → 普攻    疾电穿云刺
    (SKILL3, SKILL2),   # 20 三技能 → 二技能  飞鸟折白梅（三划二）
    (SKILL3, ATTACK),   # 21 三技能 → 普攻    双剑齐鸣
]
COMBO_NAMES = [
    "c1a",    # 一技能划普攻    踏焰追云纵
    "c1c2",   # 一技能划二技能  燎原十八拍
    "c2a",    # 二技能划普攻    疾电穿云刺
    "c3c2",   # 三技能划二技能  飞鸟折白梅
    "c3a",    # 三技能划普攻    双剑齐鸣
]

# ★★ 长按派生（22..26）—— 与上面的「划」只差一点：第二个键**按住不放**
#
# 用户 2026-11-07 连续口述（原文）：
#   「侠影佐助奥义有三种释放方式，每种都不一样：c1加c2长按(向前抓取，可接c3)；
#     c2长按（不可接技能)；c3加c2长按(出伤最快，不可接)」
#   「绝大部分奥义释放都是消耗四个奥义点」
#   「实战中盲目释放奥义会导致自身没奥义点，此时如果被抓到奥义后摇就输了」
#   「c3c2和c3a都不会消耗奥义点，这两技能都只能算是三技能的派生形式」
#   「侠影佐助c1a和c1长按a释放形式不同，c3a和c3长按a也不同，
#     本质就是c1a后摇阶段可以再接平a派生」
#   「侠影佐助c3长按a也不一样」
#
# 由此确立：**短按/长按是两种不同的派生**，不只是奥义才用长按。
#   22 ult_a = 一技能短 → 二技能长 900ms   向前抓取，**可接三技能**，扣 4 点
#   23 ult_b =            二技能长 900ms   不可接技能，扣 4 点
#   24 ult_c = 三技能短 → 二技能长 1200ms  **出伤最快**，不可接，扣 4 点
#   25 c1La  = 一技能短 → 普攻长 900ms     与 c1a(17) 不同，不扣点
#   26 c3La  = 三技能短 → 普攻长 900ms     与 c3a(21) 不同，不扣点
#
# 实测确认（2026-11-07 22:05，训练场，宇佐助[侠隐江湖] vs 迪达拉）：
#   A) c1 短 + c2 长 900ms    orbs 4→0  Δ=-4   ← 奥义
#   D) c3 短 + c2 长 1200ms   orbs 4→0  Δ=-4   ← 奥义
#   单独 c2 短 / c2 长 / c3 短 / c3c2 / c3a   全部 Δ=0（不扣点）
# 所以之前代码里 `if nm == "skill3" and orbs <= 0: continue` 这类闸门**永远不成立**，
# 是死代码；真正需要闸门的是 ult_a/b/c。
HOLD_SPEC = [
    # (前置短按键 or None, 长按键, 长按毫秒, 间隔毫秒, 是否奥义)
    (SKILL1, SKILL2, 900, 300, True),    # 22 ult_a
    (None,   SKILL2, 900, 0,   True),    # 23 ult_b
    (SKILL3, SKILL2, 1200, 300, True),   # 24 ult_c
    (SKILL1, ATTACK, 900, 300, False),   # 25 c1La
    (SKILL3, ATTACK, 900, 300, False),   # 26 c3La
]
HOLD_NAMES = ["ult_a", "ult_b", "ult_c", "c1La", "c3La"]
ULT_COST = 4             # 奥义消耗奥义点数（用户：「绝大部分奥义释放都是消耗四个奥义点」）

# ★★ 奥义点的「退化」规则（用户 m38536 口述，原文）：
#   「你在三个奥义点的时候点了 c1 再长按 c2，只能释放长按 c2 的奥义；
#     如果你在三个奥义点的时候释放 c1 长按 c2，当 c1 长按 c2 命中敌人时
#     你就能释放奥义了。」
#
# 拆成两条工程事实：
#   1. **`ult_a` 不是「独立招式」，而是 `c1` + `ult_b` 的串联**。所以点数不足时
#      它退化成 `ult_b`（只长按 c2）——按得出来动作，但放不出奥义。
#   2. **`c1` 命中会 +1 点**（实测：orbs 0 → 1，见 runtime/nrt_hold.py 的
#      `[hold] 动作 ult_a(22) 起 orbs=0 终 orbs=1`）。所以 **3 点 + c1 命中
#      = 够 4 点 → 奥义成立**。
#
# 于是闸门**不能**写成统一的 `orbs >= ULT_COST`：
#   ult_a：orbs >= 3 就值得放（赌 c1 命中补最后 1 点）；orbs >= 4 必成
#   ult_b：orbs >= 4（没有任何攒点途径）
#   ult_c：orbs >= 4（前置 c3 不攒点，实测 c3 短按 Δorbs=0）
ULT_MIN_ORBS = {
    FIRST_HOLD + 0: 3,   # ult_a：c1 命中补 1 点，3 点可赌
    FIRST_HOLD + 1: 4,   # ult_b
    FIRST_HOLD + 2: 4,   # ult_c
}

ACTION_NAMES = MOVE_NAMES + ["still"] + [
    "attack", "skill1", "skill2", "skill3", "substitute", "extra",
    "summon", "scroll",
] + COMBO_NAMES + HOLD_NAMES

# 本地冷却（秒）—— 全部实测，见 docs/README.md 的「资源模型」一节
#
# 实测依据（2026-11-01，1280x720，练功场打木桩）：
#   skill3 黄色倒计时 12.0s（probe_energy 采样：t=0.61 出现，t=11.95 最后，t=12.47 恢复）
#   skill2 没有倒计时数字，靠能量：满 0.92 → 用掉 0.47 → 约 13s 回满 0.92
#   skill1 不消耗能量，前摇约 1.2s（密集按压时最快 1.2s 能再命中一次）
#   attack 无 CD，前摇约 0.25s
#   替身 未实测，沿用保守 5s  ← ★ 2026-11-12 作废，见下
#   通灵/密卷 冷却很长，先按 20s / 15s 保守值（真正的 CD 靠 UI 就绪态判断，
#   见 nrt_obs.StateExtractor.buttons；本地值只是防止连按）
CD = {
    ATTACK: 0.25,
    SKILL1: 1.2,
    SKILL2: 3.0,     # 名义值；真正门槛见 ENERGY_COST / ENERGY_FLOOR
    SKILL3: 12.0,
    # ★★ 2026-11-12 修：5.0 → 15.0。原来这里写「替身未实测，沿用保守 5s」，
    #   于是 `nrt_env` 的 `v[7]=sub_cd` 用 5 s 归一，日志 `obs34[7]` 实测
    #   2376 拍**恒为 0.0**（5 s 内早就过了），这一整维是常量、白给。
    #
    #   真值来源：官方 `FighterState.substitute_cd`（`state_schema.json` 字段 #23，
    #   单位秒）。`models/nn/fs_235831.jsonl` 里 978 帧、15 个唯一值，
    #   序列 15→14→13→…→1，每拍减 1。
    #
    #   ⚠ **满值不是恒定 15，也不是按角色固定的**（用户 m11305 的判断成立）：
    #   实测 12 次跳升的峰值分别是 15/12/15/8/14/15/11/12/7/12/12/13，
    #   铺在整个 7~15 区间。我一度想按 char_id 建表，但**逐 char 复核就破产**：
    #   同一个 char 90211001 的峰值就有 12/14/15 三种，90024001 有 11/12/15，
    #   90110001 有 7/12/13 —— 差的是采样密度，不是角色。
    #   抓包相邻采样间隔 p50 仅 0.08 s，但有 8 个间隔 >1.6 s（最大 24.81 s，
    #   另有 -35.72 s 的负间隔 = `t` 每局重置）。12 次跳升里只有 4 次能由采样
    #   缺口解释，另 8 次解释不了 —— 说明还有别的重置源（替身之外的效果也会
    #   重置它），**这份抓包不足以给「满 CD」定值**。
    #
    #   所以这里的 15.0 是**归一化分母**（对齐 `obs_contract.SUB_CD` 与
    #   `rhythm.SUB_CD`，取实测上界），不是「替身 CD 就是 15 秒」的断言。
    #   真要拿真值只有一条路：实战里接活的 `FighterState`（`proto_live2.py`），
    #   训练场做不到（AI 不实例化 → 没有 blob）。
    SUB: 15.0,
    EXTRA: 3.0,
    SUMMON: 20.0,
    SCROLL: 15.0,
}


def sub_cd_of(char_id=None):
    """替身满 CD（秒，归一化分母）。`char_id` 目前**不参与**取值。

    保留参数是为了将来接上实战 `FighterState` 后按角色细化；现在没有可用
    的按角色真值（见 `CD[SUB]` 那段注释），所以一律返回 `CD[SUB]`。
    """
    return float(CD.get(SUB, 15.0))
for _i in range(FIRST_COMBO, NUM_ACTIONS):
    CD[_i] = 4.5

# ===== 能量模型（用户确认：二技能没有固定 CD，取决于能量条） =====
# chakra_self 是屏幕左侧紫色连续条的像素占比：满 ≈ 0.92，放完二技能 ≈ 0.47
ENERGY_FULL = 0.92
ENERGY_FLOOR = 0.55      # 低于此值放不出消耗型技能
ENERGY_COST = {
    SKILL1: 0.0,         # 一技能不耗能量（实测 0.92 → 0.92）
    SKILL2: 0.45,        # 实测 0.92 → 0.47
    SKILL3: 0.0,
    SUB: 0.0,
    ATTACK: 0.0,
    SUMMON: 0.0,         # 通灵/密卷走独立冷却，不吃能量
    SCROLL: 0.0,
}
# 连招起步技消耗多少，连招就吃多少
for _ci, (_a, _b) in enumerate(COMBO_PAIRS):
    ENERGY_COST[FIRST_COMBO + _ci] = ENERGY_COST.get(_a, 0.0)

# 连招依赖的起手技能：起手技在冷却时整条连招不可用
COMBO_DEPENDS = {
    17: SKILL1,   # 踏焰追云纵 = 一划普攻
    18: SKILL1,   # 燎原十八拍 = 一划二
    19: SKILL2,   # 疾电穿云刺 = 二划普攻
    20: SKILL3,   # 飞鸟折白梅 = 三划二   ← 用户纠正，起手是三技能
    21: SKILL3,   # 双剑齐鸣 = 三划普攻
}

# 动作索引 -> nrt_obs.BTN_NAMES 里的按钮名（读 UI 冷却状态用）
BTN_NAME_OF = {
    ATTACK: "attack",
    SKILL1: "skill1",
    SKILL2: "skill2",
    SKILL3: "skill3",
    SUB: "substitute",
}
# 反向映射（agent 的动作掩码用）
KEY_OF = BTN_NAME_OF

# ===== 角色定位：每个动作在「博弈」里的角色 =====
# 用于给策略层加先验，而不是让模型从零学「什么时候该防守」
OFFENSE = {ATTACK, SKILL1, SKILL2, SKILL3, SUMMON, SCROLL} | set(range(FIRST_COMBO, NUM_ACTIONS))
DEFENSE = {SUB}
POSITION = set(range(0, 9))

# 防守资源：受击瞬间才值得用。用掉之后没有保护，所以冷却期要打得保守。
DEFENSIVE_RESOURCES = {SUB: 5.0}

# ===== 奥义后摇：能不能接技能（用户 2026-11-07 口述） =====
# m38274：「c1加c2长按(向前抓取，可接c3)；c2长按(不可接技能)；c3加c2长按(出伤最快，不可接)」
# m38712：「长按c2奥义不可接技能，也就是说长按c2奥义后按住一技能时，正好会在对方
#           起身时释放一技能，此时对方处于起身无敌状态」
#
# 也就是说：**不可接技能的奥义打完，必须留足后摇空转**。如果立刻按下一个技能，
# 它会在对方「起身无敌」的那几帧里起手 → CD 白交、还可能吃对手反打。
# 所以策略层对这两个动作要插一段强制 still（`autoplay` 的 `_atk_hold`）。
ULT_CAN_CHAIN = {
    FIRST_HOLD + 0: True,    # 22 ult_a：向前抓取，可接 c3
    FIRST_HOLD + 1: False,   # 23 ult_b：不可接技能
    FIRST_HOLD + 2: False,   # 24 ult_c：出伤最快，不可接
}


def ult_chainable(a):
    """这个奥义打完能不能接技能。非奥义返回 None（不适用）。"""
    return ULT_CAN_CHAIN.get(a) if is_ult(a) else None


def locks_interrupt(a):
    """按下这个动作后，是否要禁止后续技能抢占（不可接技能的奥义 + 长按派生）。"""
    return is_hold(a)


def is_move(a):
    return a < 9


def is_combo(a):
    return FIRST_COMBO <= a < FIRST_HOLD


def is_hold(a):
    return FIRST_HOLD <= a < NUM_ACTIONS


def is_ult(a):
    """是否奥义（扣 4 点）。c1La/c3La 是长按派生但不扣点，所以不能只看 is_hold。"""
    return is_hold(a) and HOLD_SPEC[a - FIRST_HOLD][4]


def orbs_cost(a):
    """该动作消耗多少奥义点。奥义 4 点，其余 0。"""
    return ULT_COST if is_ult(a) else 0


def min_orbs(a):
    """放这个动作至少要几点（见 ULT_MIN_ORBS 的注释：ult_a 3 点可赌 c1 补点）。"""
    return ULT_MIN_ORBS.get(a, 0)


def name_of(a):
    return ACTION_NAMES[a] if 0 <= a < NUM_ACTIONS else "?"


def energy_cost(a):
    """该动作消耗多少能量（0 = 不消耗）"""
    return ENERGY_COST.get(a, 0.0)


def affordable(a, chakra):
    """当前能量够不够放这个动作"""
    cost = energy_cost(a)
    if cost <= 0:
        return True
    return chakra >= ENERGY_FLOOR


def cd_of(a, chakra=None, cd_until=None, now=None):
    """
    该动作当前是否可用。返回 (ok, reason)。

    三个条件任何一个不满足就不可用：
      1. 本地计时器（前摇/后摇）
      2. 能量门槛（二技能及以它为起手的连招）
      3. 连招还要看起手技
    """
    if cd_until is not None and now is not None:
        if cd_until.get(a, 0) > now:
            return False, "cd"
    if chakra is not None and not affordable(a, chakra):
        return False, "energy"
    dep = COMBO_DEPENDS.get(a)
    if dep is not None and cd_until is not None and now is not None:
        if cd_until.get(dep, 0) > now:
            return False, "dep-cd"
    return True, "ok"

# ===== 游戏 CD（离线权威表，2026-12-11 新增，与上面的 CD 不是一回事）=====
#
# 上面的 `CD` 是**本地退避**：防止同一动作在动画没收招时被重复选中，取的是实测前摇
# （attack 0.25 / skill1 1.2 / skill3 12.0 …）。
#
# 真正的**游戏冷却**（技能图标转圈的那个数字）在内存里没有字段（DEAD_ENDS B3），
# 唯一权威来源是游戏自带的 `StreamConfig/skillgroup.bytes`：
#   iid = 忍者id(5) + 槽位(2) + 变体(2)，CD 在 `f13 -> repeated f1 -> block -> f30`（帧，30fps）
# 已全量导出为 `models/skillgroup_cd.json`（3584 个忍者 / 9363 条带 CD），
# 查询走 `runtime/cd_table.py`，计时走 `runtime/skill_cd.py`。
#
# 用法：`game_cd_sec(90464, SKILL2)` -> 12.0；剩余 = max(0, 12.0 - 距释放秒数)。
# ⚠ 触发时刻必须来自**成功释放**（动画 clip 切换），不能来自物理按键 —— 冷却中按键
#   照样进录像，拿按键当触发会把 CD 算成 0（见 skill_cd.py 的输入契约）。

CD_SLOT_OF = {
    ATTACK: 'attack',
    SKILL1: 'skill1',
    SKILL2: 'skill2',
    SKILL3: 'skill3',
    SUB: 'sub',
    SUMMON: 'summon',
    SCROLL: 'scroll',
    EXTRA: 'extra',
}


def game_cd_sec(ninja_id, action):
    """该忍者这个动作的游戏 CD（秒）。查不到返回 None（不是 0 —— 0 表示「无 CD」）。"""
    slot = CD_SLOT_OF.get(action)
    if slot is None or not ninja_id:
        return None
    try:
        import cd_table
        return cd_table.cd_seconds(ninja_id, slot)
    except Exception:
        return None


def game_cd_map(ninja_id):
    """{action: 秒} 全动作游戏 CD 表（只含有 CD 的动作）。"""
    out = {}
    for a in CD_SLOT_OF:
        s = game_cd_sec(ninja_id, a)
        if s:
            out[a] = s
    return out

# ===== 释放合法性（物理按键流 → 真实释放流）=====
#
# 2026-12-11 实测（train/press_cast.py，1397 回合 / 1155.7 分钟真人录像）：
#   物理按键里有 46~81% 是**冷却中连点**，不产生任何释放：
#     U_skill1 press 7374 → cast 3420（46.4%）
#     I_skill2 press 6925 → cast 3758（54.3%）
#     K_scroll press 6227 → cast 2203（35.4%）
#     L_summon press 2775 → cast  970（35.0%）
#     O_skill3 press 1340 → cast  251（18.7%）
#   间隔/配置CD 的比值分布是**双峰**：0~0.1 档（缓冲连点）与 1.0~1.6 档（真释放），
#   0.5~0.9 档几乎没有样本 —— 玩家要么在 buffering，要么在读 CD，不存在「掐着 0.8 按」。
#   所以判据用 `gap >= cd_frames` 是一刀切的干净分界，不需要模糊阈值。
#
# ⚠ 这是**离线语料**的结论。在线推理时释放时刻仍必须来自动画 clip 切换
#   （DEAD_ENDS L4），不能用这个函数代替 —— 它需要知道忍者 id 且只能事后判定。


def cast_ok(ninja_id, action, gap_frames):
    """这次按键算不算一次真实释放。gap_frames = 距同槽上次按下的帧数。

    返回 (ok, why)：ok=False 表示冷却中连点（不产生释放）。
    查不到 CD（未知忍者/无 CD 槽）时保守返回 True。
    """
    cd = game_cd_sec(ninja_id, action)
    if not cd:
        return True, 'no-cd'
    need = int(round(cd * 30.0))
    if gap_frames is None:
        return True, 'first'
    if gap_frames >= need:
        return True, 'ready'
    return False, 'cooling(%d<%dfr)' % (gap_frames, need)


def cast_series(ninja_id, presses):
    """[(frame, action), ...] → [(frame, action, is_cast), ...]。逐槽独立判。"""
    last = {}
    out = []
    for fr, a in presses:
        slot = CD_SLOT_OF.get(a)
        if slot is None:
            out.append((fr, a, True))
            continue
        p = last.get(slot)
        ok, _why = cast_ok(ninja_id, a, None if p is None else fr - p)
        if ok:
            last[slot] = fr
        out.append((fr, a, ok))
    return out
