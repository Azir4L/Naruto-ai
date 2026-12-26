"""
arena_rules.py —— 决斗场战术规则引擎

把 docs/ARENA_MECHANICS.md 里从官方/社区资料核对出的机制，写成可执行的判据。

设计原则
--------
1. **只做偏置，不做硬锁**。规则给出 (加成, 禁止) 两类权重，由 agent 乘到模型概率上。
   硬掩码只用于「物理上不可能」的情况（技能 CD 中、能量不足），那是 nrt_actions 的事。
2. **所有数值都可实证**。每个常量后面写清来源，标 calibrated 的是本项目实测，
   标 doc 的是官方/社区资料（见 docs/ARENA_MECHANICS.md），标 assumed 的是暂定值待标定。
3. **状态自洽**：对手替身 CD、我方奥义点这些游戏不直接给，靠事件推断维护。

术语
----
身位 = 脚下蓝色光圈直径。场地 X 约 10 身位、Y（深度）约 4 身位。
本项目用归一化坐标 [0,1] 描述屏幕位置，1 个单位 ≈ 10 身位 → 0.1 单位 = 1 身位。
"""
from __future__ import annotations

import math

# ------------------------------------------------------------------ 常量（带来源）
# 替身：CD 15s、无敌 2s、消耗 1 奥义点  [doc]
SUB_CD = 15.0
SUB_INVULN = 2.0
SUB_COST_ORC = 1

# 奥义点上限 4；技能命中 +1、组合技 +2、秘卷·查克拉 +2、替身 -1  [doc]
ORC_MAX = 4

# 场地：X 10 身位、Y 4 身位  [doc]
ARENA_X_UNITS = 10.0
ARENA_Y_UNITS = 4.0

# 距离阈值（归一化屏幕比例）
# RANGE_HIT/RANGE_EDGE 来自本项目 probe_cd_approach.py 实测：
#   dist > 0.5 基本打不到，dist < 0.3 稳定命中  [calibrated]
RANGE_HIT = 0.30
RANGE_EDGE = 0.50
RANGE_FAR = 0.70

# 保护机制：扫地伤害累计达被连击前血量 20% 触发起立保护  [doc]
PROTECT_SWEEP_RATIO = 0.20
# 浮空保护官方只给「一般平 a 两套」量级，没有确切百分比  [doc: 未查到确切数值]
PROTECT_KNOCKUP_RATIO = 0.25      # assumed，取 25% 作为「即将触发」的保守估计

# 金刚体窗口：放通灵/秘卷的蹲地瞬间，社区说「零点几秒」  [doc: 未查到确切毫秒]
GOLDEN_BODY_WINDOW = 0.30         # assumed

# 后摇大的技能：放空会被秒替反打。按本项目实测前摇/后摇归类  [calibrated]
# skill3(奥义) 12s CD 且后摇极大；skill2 前冲后摇中等；skill1 前摇 1.2s 较短
LONG_RECOVERY = frozenset({12, 19, 18, 21})   # skill3, c3a, c2c3, c3a 变体
# 前摇小、适合无信息起手的技能
FAST_START = frozenset({9, 10})               # attack, skill1

# 秘卷 CD 区间 15~25s  [doc]；通灵一场 3 发  [doc]
SCROLL_CD_MIN = 15.0
SUMMON_CHARGES = 3

# 能量：skill2 消耗 0.45、满 0.92  [calibrated]
ENERGY_COST_SKILL2 = 0.45


# ------------------------------------------------------------------ 对手状态推断
class OppTracker:
    """
    维护游戏不直接给出的对手状态。

    只能靠事件推断，所以每个字段都带「置信度来源」：
      * substitute_at : 最近一次观察到对手替身（视觉：对手瞬移+我们丢失连段）
      * hit_at        : 最近一次我们对对手造成伤害
      * combo_damage  : 本段连招累计伤害（用于保护机制判据）
      * state         : NORMAL / HARD_BODY / SUPER_ARMOR / DIAMOND_BODY
    """

    def __init__(self):
        self.substitute_at = -1e9
        self.hit_at = -1e9
        self.hit_count = 0
        self.combo_damage = 0.0
        self.combo_start_hp = None
        self.sweep_damage = 0.0
        self.state = "NORMAL"
        self.state_until = -1e9

    # ---- 替身 ----
    def sub_ready(self, now):
        return (now - self.substitute_at) >= SUB_CD

    def sub_remaining(self, now):
        return max(0.0, SUB_CD - (now - self.substitute_at))

    def invuln(self, now):
        """对手是否处于替身后的无敌窗口"""
        dt = now - self.substitute_at
        return 0.0 <= dt < SUB_INVULN

    # ---- 伤害 / 连段 ----
    def observe_hp(self, hp_opp, now):
        """
        喂入当前对手血量，返回本帧造成的伤害（0 表示没打到）。

        连段判定：距上次命中 < 1.2s 视为同一段连招；超过就重置累计量。
        """
        if getattr(self, "_last_hp", None) is None:
            self._last_hp = hp_opp
            return 0.0
        dmg = max(0.0, self._last_hp - hp_opp)
        self._last_hp = hp_opp

        if dmg > 1e-4:
            if now - self.hit_at > 1.2:
                # 新的一段连招
                self.combo_damage = 0.0
                self.combo_start_hp = hp_opp + dmg
                self.hit_count = 0
            self.hit_at = now
            self.hit_count += 1
            self.combo_damage += dmg
        else:
            if now - self.hit_at > 1.5 and self.combo_damage > 0:
                # 连段结束，清零
                self.combo_damage = 0.0
                self.hit_count = 0
                self.combo_start_hp = None
        return dmg

    def protection_imminent(self, hp_opp):
        """
        保护机制是否即将触发。

        扫地累计 >= 20% 必触发；浮空用 25% 做保守预警（官方只给「两套普攻」量级）。
        """
        if not self.combo_start_hp:
            return False
        base = max(0.05, self.combo_start_hp)
        return (self.combo_damage / base) >= PROTECT_KNOCKUP_RATIO

    def sweep_threshold_hit(self, hp_opp):
        if not self.combo_start_hp:
            return False
        base = max(0.05, self.combo_start_hp)
        return (self.sweep_damage / base) >= PROTECT_SWEEP_RATIO

    # ---- 状态机 ----
    def set_state(self, state, now, hold=0.0):
        self.state = state
        self.state_until = now + hold

    def current_state(self, now):
        if now >= self.state_until:
            return "NORMAL"
        return self.state


# ------------------------------------------------------------------ 规则引擎
def evaluate(st, opp: OppTracker, now, cd_until=None, orc_points=4):
    """
    输入当前状态与对手追踪器，输出战术决策。

    返回 dict：
      boost   : {action_index: 权重}   乘到模型概率上（>1 鼓励）
      forbid  : set(action_index)      乘 0.05（软禁止）
      hard    : set(action_index)      乘 0（物理禁止）
      intent  : str                    便于日志的当前意图
      reasons : [str]                  命中的规则编号，便于回放分析
    """
    boost, forbid, hard = {}, set(), set()
    reasons = []

    hp_s = st.get("hp_self", 1.0)
    hp_o = st.get("hp_opp", 1.0)
    ch = st.get("chakra_self", 0.0)
    dist = st.get("dist")
    if dist is None:
        dist = RANGE_FAR
    margin = hp_s - hp_o

    # 动作索引（与 nrt_actions 一致）
    MOVE = list(range(8))
    ATTACK, SKILL1, SKILL2, SKILL3, SUB, EXTRA = 9, 10, 11, 12, 13, 14
    SUMMON, SCROLL = 15, 16
    COMBOS = list(range(17, 22))

    def add(actions, w):
        for a in actions:
            boost[a] = max(boost.get(a, 1.0), w)

    # ---------------- R4 / R12：奥义点与脱身 ----------------
    sub_up = (now - opp.substitute_at) >= SUB_CD
    if orc_points <= 0:
        # 没有奥义点就不能替身 → 贴脸连段等于自杀
        # 没有奥义点 = 被连招无法替身脱身，所以只能保持距离消耗
        add(COMBOS, 0.3)
        add([ATTACK], 0.8)
        reasons.append("R4:无奥义点→保守")

    # ---------------- R2：对手替身后无敌窗口 ----------------
    if opp.invuln(now):
        for a in [ATTACK, SKILL1, SKILL2, SKILL3, SUMMON] + COMBOS:
            hard.add(a)          # 打不动，纯浪费
        add(MOVE, 0.7)           # 拉开
        reasons.append("R2:对手无敌中→不投技能")

    # ---------------- R3：替身后的压制窗口 ----------------
    elif not sub_up and not opp.invuln(now):
        # 对手替身进入 CD 且无敌已过 → 进攻窗口
        add([ATTACK, SKILL1] + COMBOS, 1.6)
        if orc_points >= 1:
            add([SKILL2], 1.3)
        reasons.append("R3:压制窗口")

    # ---------------- R1：对手替身可用且距离远 ----------------
    if sub_up and dist > RANGE_EDGE:
        for a in LONG_RECOVERY:
            forbid.add(a)
        add([SUMMON], 1.4)       # 用全屏通灵拉近距离
        add([SKILL2], 1.2)       # 前冲位移
        reasons.append("R1:远距+替身可用→禁用长后摇")

    # ---------------- R13：Y 轴未对齐不发起手 ----------------
    # 用归一化屏幕坐标的纵向差当作 Y 轴错位的代理指标
    sp = st.get("self_pos")
    op = st.get("opp_pos")
    if sp and op:
        dy = abs(sp[1] - op[1]) * ARENA_Y_UNITS / 0.25   # 粗换算成「身位」
        if dy >= 1.0:
            for a in [SKILL1, SKILL2, SKILL3] + COMBOS:
                forbid.add(a)
            add(MOVE, 1.5)
            reasons.append("R13:Y轴错位→先对齐")

    # ---------------- R7：金刚体（对手放秘卷/通灵/奥义） ----------------
    if opp.current_state(now) == "DIAMOND_BODY":
        for a in [ATTACK, SKILL1, SKILL2, SKILL3] + COMBOS:
            hard.add(a)
        add(MOVE, 1.2)
        reasons.append("R7:金刚体→后撤")

    # ---------------- R6：霸体 → 只能抓取 ----------------
    if opp.current_state(now) == "SUPER_ARMOR":
        for a in [ATTACK, SKILL1] + COMBOS:
            forbid.add(a)
        add([SKILL3, SCROLL], 1.0)
        reasons.append("R6:霸体→抓取")

    # ---------------- R5：硬体（对手正在放技能）→ 技能可打断 ----------------
    if opp.current_state(now) == "HARD_BODY":
        add([SKILL1, SKILL2], 1.4)
        forbid.add(ATTACK)       # 普攻打不断硬体
        reasons.append("R5:硬体→技能打断")

    # ---------------- R8 / R9 / R10：保护机制 ----------------
    if opp.protection_imminent(hp_o):
        for a in [ATTACK] + COMBOS:
            forbid.add(a)
        add(MOVE, 1.6)
        add([SKILL3], 1.0)       # 奥义无视保护减伤
        reasons.append("R8:保护将触发→收手")

    if opp.sweep_threshold_hit(hp_o):
        forbid.add(ATTACK)
        reasons.append("R10:扫地达阈值→停扫地")

    # ---------------- R14：贴墙 ----------------
    if sp and (sp[0] < 0.12 or sp[0] > 0.88):
        for a in LONG_RECOVERY:
            forbid.add(a)
        add(MOVE, 1.4)
        reasons.append("R14:贴墙→回中")

    # ---------------- 能量约束（calibrated）----------------
    if ch < ENERGY_COST_SKILL2:
        hard.add(SKILL2)
        for a in [17, 18]:       # c2a / c2c3 都以 skill2 起手
            hard.add(a)

    # ---------------- 距离分层 ----------------
    if dist <= RANGE_HIT:
        add([ATTACK, SKILL1] + COMBOS, 1.5)
        forbid.add(SUMMON)       # 贴脸放通灵浪费
    elif dist <= RANGE_EDGE:
        add([SKILL2], 1.3)
        add([ATTACK], 1.1)
    elif dist <= RANGE_FAR:
        add([SKILL2, SUMMON], 1.2)
    else:
        add(MOVE, 1.5)
        add([SUMMON], 1.3)
        for a in [ATTACK] + COMBOS:
            forbid.add(a)

    # ---------------- R11：血差 > 30% 才骗替身 ----------------
    if margin < -0.30 and sub_up and dist > RANGE_HIT:
        # 骗替身 = 靠近但不出手
        add(MOVE, 1.3)
        forbid.add(ATTACK)
        reasons.append("R11:劣势→骗替身")

    # ---------------- 斩杀窗口 ----------------
    if hp_o < 0.35 and orc_points >= ORC_MAX:
        add([SKILL3], 2.2)
        reasons.append("R-斩杀:奥义")

    # 去掉同时出现在 hard 里的 boost
    for a in hard:
        boost.pop(a, None)

    # intent 只用于日志/调试，按「最该做什么」的优先级排序。
    # 注意顺序：安全相关（无敌、保护、金刚体）> 资源相关（无奥义点）> 位置相关。
    if opp.invuln(now):
        intent = "disengage"          # 对手无敌，先退
    elif opp.current_state(now) == "DIAMOND_BODY":
        intent = "disengage"
    elif opp.protection_imminent(hp_o):
        intent = "reset_combo"        # 保护将触发，立刻收招
    elif orc_points <= 0:
        intent = "conserve"           # 无奥义点 = 无法替身，禁止贴脸
    elif not sub_up and dist <= RANGE_EDGE:
        intent = "pressure"           # 对手替身 CD 中，压制
    elif dist > RANGE_FAR:
        intent = "approach"
    elif dist <= RANGE_HIT:
        intent = "engage"
    else:
        intent = "neutral"

    return dict(boost=boost, forbid=forbid, hard=hard,
                intent=intent, reasons=reasons)


def apply(bias, probs, mask=None):
    """
    把规则结果乘到概率上。

    probs: numpy array (N,)
    返回新的概率数组（已重新归一化）。
    """
    p = probs * 1.0
    for a, w in bias["boost"].items():
        if a < len(p):
            p[a] *= w
    for a in bias["forbid"]:
        if a < len(p):
            p[a] *= 0.05
    for a in bias["hard"]:
        if a < len(p):
            p[a] = 0.0
    if mask is not None:
        p = p * mask
    s = p.sum()
    if s <= 1e-8:
        # 全被禁 → 退化为「随便走一步」
        p = (mask if mask is not None else (probs > 0).astype(float)) * 1.0
        if p.sum() <= 1e-8:
            p = probs * 0.0
            p[8] = 1.0          # still
        s = p.sum()
    return p / s


if __name__ == "__main__":
    # 自检：四种典型局面
    import time
    now = time.time()
    base = dict(hp_self=0.9, hp_opp=0.4, chakra_self=0.8,
                dist=0.18, self_pos=[0.5, 0.9], opp_pos=[0.52, 0.88])
    for name, st, orc in [
        ("优势贴身", base, 4),
        ("均势中距", dict(base, hp_self=0.8, hp_opp=0.8, dist=0.4), 2),
        ("劣势远距", dict(base, hp_self=0.4, hp_opp=0.8, dist=0.85), 1),
        ("无奥义点", dict(base, chakra_self=0.3), 0),
    ]:
        t = OppTracker()
        b = evaluate(st, t, now, orc_points=orc)
        print("%-8s intent=%-12s reasons=%s" % (name, b["intent"], b["reasons"]))
