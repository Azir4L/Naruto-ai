#!/usr/bin/env python
"""
combat_logic.py —— 火影忍者手游的战斗逻辑模型（资源互换，不是灌伤害）

用户的话（2026-11-02）：
    火影这游戏本质是资源互换，更多的是策略博弈而不是无脑灌伤

这句话决定了整个项目的方向。之前所有工作都在解决「怎么打到人」
（坐标、注入、搜敌、连招命中率），那是**执行层**。真正拉开差距的是
**资源层**：什么时候用哪个资源去换什么，以及换完之后自己还剩什么。

-------------------------------------------------------------------------------
一、六种资源
-------------------------------------------------------------------------------
每个资源都有：剩余量、恢复方式、被谁克制、换掉之后暴露什么。

1. 血量（HP）—— 唯一不可再生的资源
   其他五种都随时间/命中恢复，血量不能。所以「用血换技能」永远是亏的，
   除非换到的是「击杀窗口」（对手血量低于一套连招的伤害）。

2. 能量（紫条，chakra_self，0~0.92）
   恢复：随时间 + 命中回能。消耗：二技能 0.45（全院最贵）。
   换算：0.45 能量 ≈ 一次二技能 ≈ 一次起手机会。
   → 能量是**进攻货币**。有空能量不用是浪费，但用在打不到的地方是白给。

3. 奥义点（4 格）
   攒满 4 点才能放真奥义。它本质是「已经打出来的优势」的记账，
   不是随时能按的按钮。普通奥义（不满 4 点）是格挡/低伤，真奥义才是收割。
   → 攒点期间不该为了换血把连招浪费在远处。

4. 替身（索引 13）
   受击瞬间脱身。这是**唯一的防守资源**，也是全场最容易被滥用的资源。
   用掉之后的 5 秒你就是裸的：对面一套连招能吃满。
   → 替身不是攻击键。它的正确用法是「被起手时」而不是「我起手时」。
   → 反过来：对手替身在 CD 的时候，是我们唯一能放心打满一套的窗口。

5. 通灵（索引 15）
   召唤物出场（实测放出「自来也」），独立长冷却，属于**一次性场面压制**。
   它不需要命中才能产生价值（召唤物会自己行动/占场），
   所以它是「换节奏」而不是「换血」。
   → 正确时机：对手替身在 CD / 对手被连招硬直 / 需要打断对手节奏。
   → 错误时机：空放（对手在屏幕外、或者刚开局双方满资源对峙）。

6. 密卷（索引 16）
   增益/控制（实测「移动速度提升 10%」），长冷却。
   增益类资源的价值在**持续期内的行动次数**，所以要在「马上要打」之前开，
   而不是开完站着不动。
   → 正确时机：即将进入交战（追人或开打）的前 1~2 秒。

-------------------------------------------------------------------------------
二、资源互换的判定（这才是策略层）
-------------------------------------------------------------------------------
把每个动作看成「付出什么 / 换到什么」：

    普攻      付出：无（只花时间）           换到：小额伤害 + 回能 + 攒奥义点
    一技能    付出：1.2s 前摇 + 位置        换到：起手/位移/连招入口
    二技能    付出：0.45 能量 + 前摇        换到：位移突进 + 高伤
    三技能    付出：12s 冷却                换到：格挡/大伤害（最贵的资源）
    替身      付出：5s 裸奔窗口             换到：脱离对手连招
    通灵      付出：一次长冷却               换到：场面压制 / 打断节奏
    密卷      付出：一次长冷却               换到：一段时间内的机动优势
    连招      付出：起手技 + 贴身位置        换到：成吨伤害（但**必须打到**）

关键结论（来自实测，不是推测）：
    * dist > 0.5 时技能打不到（probe_cd_approach.py：8 轮全 miss）
    * dist < 0.3 时稳定命中（同实验）
    → 所以「远程放技能」= 拿真资源换空气。这是最大的资源浪费。

-------------------------------------------------------------------------------
三、局面状态机（用资源存量判断该干什么，而不是看血量绝对值）
-------------------------------------------------------------------------------
不用血量百分比，用**双方资源的相对差**：

    ADVANTAGE  我方能量足 + 对手替身 CD  → 压上去打满一套（最赚的窗口）
    TRADE      双方资源接近              → 用普攻/一技能试探，攒奥义点，
                                          不要先交二技能（它是唯一能追击的）
    DISADVANTAGE 我方能量空 / 替身 CD    → 拉开距离，普攻攒能量，
                                          绝不被起手（此时挨一套就是致命）

判据全部用状态里已有的量，不引入新的视觉识别：
    energy_self  = chakra_self / ENERGY_FULL
    sub_ready    = btn_cd["substitute"] == 0        （UI 就绪态）
    opp_sub_cd   = 无法直接观测 → 用「对手最近是否被起手过」近似，
                   见 OPP_SUB_WINDOW
    hp_margin    = hp_self - hp_opp

-------------------------------------------------------------------------------
四、和现有代码的关系
-------------------------------------------------------------------------------
这个模块**不做执行**，只出「局面判断 + 资源建议」，供：
    * bot_rule.py  —— 规则教师用它决定要不要开打
    * agent.py     —— 动作掩码用它把「此刻不该用的资源」从候选里去掉
    * 训练          —— 给样本打局面标签，方便按局面分桶训练

这样「策略」和「操作」就分开了：操作层（坐标/连招/帧率）已经稳定，
策略层可以用它单独迭代、单独评估，不用重录数据。
"""
from __future__ import annotations

# ===== 局面 =====
ADVANTAGE = "advantage"
TRADE = "trade"
DISADVANTAGE = "disadvantage"

# 能量阈值（占满能量比例）
ENERGY_HIGH = 0.75      # 84% 以上算「能量足」
ENERGY_LOW = 0.45       # 41% 以下算「能量空」

# 血量差阈值
HP_MARGIN_WIN = 0.20
HP_MARGIN_LOSE = -0.20

# 对手替身 CD 的推断窗口（秒）。
# 我们观测不到对手的替身状态，但可以观测「对手最近是否替身过」——
# 替身会伴随一次位移 + 一段无敌，检测起来复杂且容易误判。
# 折中做法：一旦我方成功起手（对手掉血），假设对手会用替身，
# 之后的 OPP_SUB_WINDOW 秒内不再当作「可以放心打满」。
OPP_SUB_WINDOW = 5.0

# 交战的合适距离（来自 probe_cd_approach.py 的实测）
RANGE_HIT = 0.30        # 这个距离内技能稳定命中
RANGE_EDGE = 0.50       # 超过这个距离基本打不到


def energy_ratio(st):
    """能量占满值的比例（0~1）"""
    from nrt_actions import ENERGY_FULL
    ch = float(st.get("chakra_self") or 0.0)
    return max(0.0, min(1.0, ch / max(1e-6, ENERGY_FULL)))


def sub_ready(st):
    """我方替身是否可用（UI 就绪态；attack 恒可用所以不参与）"""
    cd = st.get("btn_cd") or {}
    return cd.get("substitute") == 0


def hp_margin(st):
    a = st.get("hp_self")
    b = st.get("hp_opp")
    if a is None or b is None:
        return 0.0
    return float(a) - float(b)


def situation(st, opp_hit_recently_at=None, now=None):
    """
    返回局面标签：advantage / trade / disadvantage

    判据顺序有讲究：
      1. 能量空 → 一定是 disadvantage（没能量就没有进攻手段，硬上等于送）
      2. 替身 CD 且血量落后 → disadvantage（挨一套就死）
      3. 能量足 + 血量不落后 + 对手近期没替身 → advantage
      4. 其余 → trade
    """
    e = energy_ratio(st)
    m = hp_margin(st)
    sr = sub_ready(st)

    if e <= ENERGY_LOW:
        return DISADVANTAGE
    if (not sr) and m < 0:
        return DISADVANTAGE
    if m <= HP_MARGIN_LOSE:
        return DISADVANTAGE

    # advantage 必须是「能量足 **且** 血量有优势」两条同时成立。
    #
    # 只写 `e >= ENERGY_HIGH and m >= 0` 会出错：均势局（双方血量一样）
    # 时只要是满能量就被判成优势，策略会立刻冲上去交技能 —— 而对方
    # 资源一点没少，这就是拿血换对手的可再生资源，正是用户说的「无脑灌伤」。
    # 实测这个错误：hp 0.8/0.8、energy 0.76 被判成 advantage。
    if e >= ENERGY_HIGH and m >= HP_MARGIN_WIN:
        if opp_hit_recently_at is not None and now is not None:
            if now - opp_hit_recently_at < OPP_SUB_WINDOW:
                return TRADE      # 对手可能刚替身过、也可能随时替身，别赌
        return ADVANTAGE
    return TRADE


def should_engage(st, sit):
    """
    此刻该不该主动压上去。

    只有 advantage 才主动压。trade 用一技能/普攻试探，
    disadvantage 拉开——这条规则直接来自用户那句「资源互换」：
    资源不占优的时候开打，是用不可再生的血量去换对手可再生的资源。
    """
    if sit != ADVANTAGE:
        return False
    d = st.get("dist")
    if d is None:
        return False
    return d <= RANGE_EDGE


def resource_plan(st, sit, now=None, cd_until=None):
    """
    给出「此刻优先用哪些资源」的有序列表。

    返回 (prefer, forbid)：
      prefer  —— 建议优先考虑的动作索引（按优先级）
      forbid  —— 此刻明显不该用的动作索引

    这不是硬掩码，而是给策略层的**先验**：
    agent 的动作掩码仍然只管「能不能用」，这里管「该不该用」。
    """
    from nrt_actions import (ATTACK, SKILL1, SKILL2, SKILL3, SUB,
                             SUMMON, SCROLL, FIRST_COMBO, NUM_ACTIONS)

    prefer, forbid = [], []
    d = st.get("dist")
    e = energy_ratio(st)

    if sit == DISADVANTAGE:
        # 劣势：攒资源，别交技能
        prefer += [ATTACK, SKILL1]
        forbid += [SKILL2, SKILL3, SUMMON, SCROLL]
        forbid += list(range(FIRST_COMBO, NUM_ACTIONS))
        return prefer, forbid

    if d is not None and d > RANGE_EDGE:
        # 太远：任何技能都是浪费（实测 >0.5 打不到）
        prefer += [ATTACK]                    # 走位为主，靠动作 0..7
        forbid += [SKILL2, SKILL3]
        forbid += list(range(FIRST_COMBO, NUM_ACTIONS))
        return prefer, forbid

    if sit == ADVANTAGE:
        # 优势窗口：把贵的资源换成伤害
        prefer += list(range(FIRST_COMBO, NUM_ACTIONS))   # 连招优先
        prefer += [SKILL2, SKILL3, ATTACK]
        if (st.get("item_cd") or {}).get("summon") == 0:
            prefer.insert(0, SUMMON)          # 通灵压场，先手最赚
        if e >= ENERGY_HIGH and (st.get("item_cd") or {}).get("scroll") == 0:
            prefer.insert(0, SCROLL)          # 密卷增益，马上开打
        forbid += [SUB]                       # 替身留作防守
        return prefer, forbid

    # trade：试探 + 攒点，二技能留着追击
    prefer += [ATTACK, SKILL1]
    forbid += [SKILL3]
    return prefer, forbid


def describe(st, sit, now=None):
    """一行人类可读的局面摘要（打日志/看回放用）"""
    e = energy_ratio(st)
    d = st.get("dist")
    return ("sit=%s  hp %.3f/%.3f  margin%+.3f  energy=%.2f  sub=%s  dist=%s"
            % (sit,
               float(st.get("hp_self") or 0), float(st.get("hp_opp") or 0),
               hp_margin(st), e,
               "ready" if sub_ready(st) else "CD",
               "%.3f" % d if d is not None else "n/a"))
