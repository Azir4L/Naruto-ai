"""奖励/评价口径修正：为什么「期望伤害最大化」是错的策略目标。

## 用户 m39164 的纠正（原文）

「期望伤害的大小不应该成为评价策略优劣的唯一标准，能否处理好每一波节奏才是，
如果我在拿到先手的情况下二次起手了对面，然后我在对面快要替身时把通灵密卷技能
都交完了打伤害，那么当对面替身时，我就没法处理对面的攻击（平a无法打断硬体），
我只能等技能好才能替身，这样就会被拉开替身差；更极端的情况，如果对面带了霸体
密卷，我方带了散密卷且技能组没有抓取，我只能等散好了才能替身，也就是会被整整
挨打二十多秒，否则替身下来也只能被对面开着霸体追杀。」

## 这条纠正推翻了什么

1. **`train/policy_compare.py` 的 Δ(C−A)=+0.00835 不再是「策略更优」的证据**。
   它只证明「按期望伤害选招比专家的选法伤害更高」，而**伤害更高不等于打得赢**。
   在用户描述的场面里，把资源全部交掉换伤害恰恰是输的原因。

2. **`runtime/dps_table.py` 与 `autoplay.DPS` 的排序键 `(-dps*cover_boost, reach, i, nm)`
   从根上就是错的**：它假设「伤害/秒」是唯一效用。真实效用至少还有：
   · **资源存量**（技能/秘卷/通灵/替身还剩多少）—— 交完就等于把「应对手段」变现花掉
   · **对方替身进度**（替身快好时交大资源 = 打完就被反打）
   · **我方受击期长度**（没有可用资源时被打多久）

3. **因此「六个观测维度」里缺了最关键的两个**：
   · `sub_ready_opp`（对方替身还有多久好）—— 这决定「现在是不是交资源的窗口」
   · `my_resources`（我还能应对几次）—— 技能/秘卷/通灵的剩余数

## 本模块做什么（不碰设备、不改老逻辑）

把「节奏/资源」显式建模成三个可离线计算的量，并提供一个**替代的效用函数**，
供后续 `dps_table` / `pick_skill` / PPO 奖励使用：

  · `resource_left(...)` —— 我还有几次「应对手段」（未按下的技能 + 可用秘卷 + 可用通灵）
  · `opp_sub_pressure(...)` —— 对方替身快好（= 我该收手的压力）
  · `value_of(...)` —— 综合效用：伤害 × 安全系数 − 风险项

**不改** `autoplay.act_once()` 的行为（今天的采集还要用旧策略做对照），
只提供函数 + 一份离线重算工具，让「按节奏选招」的策略可以和「按伤害选招」比。
"""
import math

# 资源表：与 runtime/nrt_actions.py 的 27 槽、runtime/autoplay.py 的 COOLDOWN 对齐
SKILL_SLOTS = ["skill1", "skill2", "skill3"]
ITEM_SLOTS = ["scroll", "summon"]
# 秘卷/通灵数量（一场比赛各带一个，用掉就没了；训练场可无限点但实战只 1 个）
RES_ITEMS = {"scroll": 1, "summon": 1}
# 替身 CD（视频：15s；用户规则：扣 1 奥义点）
SUB_CD = 15.0
SUB_IFRAME = 1.5

# 无资源时的「挨打时长」估计（用户 m39164：极端情况可被挨打 20+ 秒）
BARE_HURT_SEC = 20.0


def resource_left(last, now, cd_of, has_scroll=True, has_summon=True):
    """我还能应对几次：未在 CD 的技能数 + 未用的秘卷 + 未用的通灵。

    `last` 是 {名字: 上次使用时刻}（`Expert.last` 的语义）；`cd_of(nm)` 返回 CD 秒。
    """
    n = 0
    for nm in SKILL_SLOTS:
        t0 = (last or {}).get(nm)
        if t0 is None or (now - t0) >= cd_of(nm):
            n += 1
    if has_scroll:
        n += 1
    if has_summon:
        n += 1
    return n


# 连段代理：对方被连到第 COMBO_HIT_LO 下之前不紧张，到 COMBO_HIT_HI 下视为「随时替身」。
# 依据用户 m39409「我方被拿先手时要拉开替身差」的反面：**正在连招时对方最想做的事
# 就是替身跑掉**，所以「我这波连了多少下」是「对方替身压力」最直接的可测代理。
COMBO_HIT_LO = 3
COMBO_HIT_HI = 9


def combo_pressure(hits_streak):
    """连段数 → 替身压力 0..1。

    ★ 为什么需要它（2026-11-12）：`opp_last_sub` 在训练场里**永远是 None**
    （木桩从不替身），旧实现因此返回中性 0.5 → 低于 `SUB_PRESSURE_HOLD=0.70`
    → 闸门一次都不会触发，等于没接。改用它之后，训练场也能测出「连到 9 下
    之后必须换成小后摇招」这条规则的收益，不必等实战数据。
    """
    if not hits_streak:
        return 0.0
    x = (float(hits_streak) - COMBO_HIT_LO) / float(COMBO_HIT_HI - COMBO_HIT_LO)
    return max(0.0, min(1.0, x))


def opp_sub_pressure(opp_last_sub, now, opp_orbs, sub_cd=SUB_CD, hstreak=None):
    """对方替身的「压力」：0 = 刚替完（我很安全），1 = 马上就好（我该收手）。

    `opp_last_sub` 是对方上次替身的时刻。三档取值：

      * 有真值（实战内存/日志）→ 用 `1 - left/sub_cd` 的计时器口径；
      * 没有真值（训练场木桩）→ 用 `combo_pressure(hstreak)` 连段代理；
      * 两者都有 → 取较大者（两个信号都在说「快了」时更该收手）。

    没有奥义点也替不了（用户规则：替身扣 1 点），所以点数 0 时压力归零。
    """
    if opp_orbs is not None and opp_orbs <= 0:
        return 0.0
    cp = combo_pressure(hstreak)
    if opp_last_sub is None:
        return cp
    left = sub_cd - (now - opp_last_sub)
    timer = 1.0 if left <= 0 else max(0.0, min(1.0, 1.0 - left / sub_cd))
    return max(timer, cp)


def risk_factor(res_left, sub_pressure, bare_hurt_sec=BARE_HURT_SEC):
    """风险系数（乘在「伤害」上的折损）。

    思路：资源越少、对方替身越近，同样的伤害越「贵」——
    因为接下来没有手段应对，会用「挨打时长」偿还。

      res_left 3+ 且压力低 → 1.0（可以放手打）
      res_left 1  且压力高 → 0.25（这一波打完就裸了）
    """
    base = 1.0
    if res_left <= 0:
        base = 0.10
    elif res_left == 1:
        base = 0.40
    elif res_left == 2:
        base = 0.75
    # 对方替身越快好，越该收手
    base *= (1.0 - 0.55 * max(0.0, min(1.0, sub_pressure)))
    return max(0.05, base)


def value_of(dmg, res_left, sub_pressure, orbs_after=None):
    """一波交出去的综合效用。

    显式把「伤害」折成「有效伤害」：
        value = dmg × risk_factor(res_left, sub_pressure)
    并给「奥义点耗尽」额外扣分（用户 m38247：盲目释放奥义会导致自身没奥义点，
    被抓到后摇就输了）。
    """
    v = float(dmg) * risk_factor(res_left, sub_pressure)
    if orbs_after is not None and orbs_after <= 0:
        v *= 0.6
    return v


# ── 离线重算：把历史日志按「节奏效用」重新排序，看专家 vs 伤害策略谁更优 ──

def value_from_log(rows, cd_of, hz=10.0):
    """从 .cap/*.jsonl 的若干行算「节奏效用」序列。

    只用日志里有的东西：`t`（拍）、`aname`、`dmg`、`hit`、`orbs`。
    替身/秘卷/通灵的「已用」从动作序列推（出现即算用掉）。
    """
    last = {}
    used_item = {"scroll": False, "summon": False}
    vals = []
    for r in rows:
        t = float(r.get("t", 0)) / float(hz)
        nm = r.get("aname") or ""
        dmg = float(r.get("dmg") or 0.0)
        orbs = r.get("orbs")
        res = resource_left(last, t, cd_of,
                            has_scroll=not used_item["scroll"],
                            has_summon=not used_item["summon"])
        # 对方替身压力：日志里没有对方替身时刻 → 用「我方替身」的节奏近似
        sub_p = opp_sub_pressure(last.get("sub"), t, None)
        v = value_of(dmg, res, sub_p, orbs)
        vals.append({"t": t, "aname": nm, "dmg": dmg, "res": res,
                     "sub": round(sub_p, 3), "value": round(v, 6)})
        if nm in SKILL_SLOTS or nm == "sub":
            last[nm] = t
        if nm in ("scroll", "summon"):
            used_item[nm] = True
    return vals


# ══════════════════════════════════════════════════════════════════════════
# ★★★ 2026-11-08 重写：用户 m39409 纠正了「对方替身将好」该怎么办
# ══════════════════════════════════════════════════════════════════════════
# 用户原话（两段）：
#
#   「p0-A 这种决策是有问题的，对方替身快好时没必要走位导致掉招，只要保证对方
#     替身好时我方不漏后摇就行了，即这时的动作必须是小后摇动作（比如侠佐的
#     1A, 4A, c3a 等等）。」
#
#   「如果我方被拿先手（对方替身比我们先好），而此时我方正在对对方连招，我方
#     要做的是拉开替身差，而不是持续连招导致露出后摇被再次起手导致陷入回合制。
#     对方如果是高伤害的忍者，我方打回合制是很不利的。」
#
# 拆成两条**互斥**的规则（这才是原来的方案错在哪）：
#
#   规则 1（我领先或持平）：**继续打，但只许低后摇动作**。
#           原方案走位是错的 —— 白掉招，还把自己推出射程。
#   规则 2（我落后 = 被拿先手）：**立刻停止连招、拉开替身差**。
#           继续打会露后摇 → 被再起手 → 陷入回合制。
#
# 「替身差」首次有了可计算定义 = `sub_diff()`。

# 各招后摇（拍，10 Hz）。来源两处：
#   · 实测：`autoplay.act_once()` 里 `_atk_hold` 的现有取值
#     （skill2 9 / c1c2 6 / c2a 6 / 其余 5 / attack 3 / 长按派生 16~20）
#   · 用户 m39409 点名的小后摇动作：侠佐 **1A、4A、c3a**
# 注意 `_atk_hold` 是「不许走位的拍数」，不完全等于后摇，但同向单调，
# 用它当分级依据已经够（真正的后摇要在起手帧数据里读，本项目还没有）。
RECOVERY_TICKS = {
    "attack": 3,        # 1A / 4A（用户点名）
    "c3a": 5,           # 用户点名
    "c3c2": 5,
    "skill1": 5,
    "skill3": 5,
    "c1a": 5,
    "c1c2": 6,
    "c2a": 6,
    "scroll": 5,
    "summon": 5,
    "skill2": 9,        # 最长的一个
    "sub": 9,           # 替身后摇（用户：零点几秒）
    "ult_a": 16,        # 长按派生后摇极长，而且不可接技能
    "ult_b": 20,
    "ult_c": 20,
    "c1La": 16,
    "c3La": 16,
}
# 后摇 <= 这个拍数的算「小后摇」，可以在对方替身将好时安全使用
# （5 拍 = 0.5 s；对方替身落地后 0.几秒才可能起手，留够了）
LOW_RECOVERY_MAX = 5


def recovery_of(name):
    """该招的后摇拍数（未知招按 8 = 偏保守处理）。"""
    return int(RECOVERY_TICKS.get(name, 8))


def is_low_recovery(name):
    """是不是「小后摇」动作 —— 对方替身将好时只许用这类。"""
    return recovery_of(name) <= LOW_RECOVERY_MAX


def sub_diff(my_sub_t, opp_sub_t, now, sub_cd=SUB_CD):
    """替身差。**> 0 表示我落后**（对方替身比我先好）。

    用户 m39409：「我方被拿先手（对方替身比我们先好）」—— 就是这个量 > 0。
    任一方时刻未知（None）时返回 0（判不出，按持平处理，保守走规则 1）。
    """
    if my_sub_t is None or opp_sub_t is None:
        return 0.0
    my_left = max(0.0, sub_cd - (now - my_sub_t))
    opp_left = max(0.0, sub_cd - (now - opp_sub_t))
    return my_left - opp_left


# 决策动作
GO = "go"                 # 照原样出手
SWAP = "swap"             # 换成小后摇的招
DISENGAGE = "disengage"   # 停手，拉开替身差


def gate_decision(sk, cands, my_sub_t, opp_sub_t, now,
                  sub_pressure, need=2, hold=0.70, sub_cd=SUB_CD):
    """节奏闸门：给出 (决策, 实际该放的招)。

    参数
      sk         `pick_skill()` 选出来的那招（名字）
      cands      **同一拍可用的全部招**（名字列表，已过 CD/射程/点数闸门）
      my_sub_t   我方上次替身时刻（None = 未知/本局还没替过）
      opp_sub_t  对方上次替身时刻（None = 未知）
      now        当前时刻（秒）
      sub_pressure  `opp_sub_pressure(...)` 的结果

    返回
      (GO, sk)               —— 照原样打
      (SWAP, safer)          —— 换成一招小后摇的（cands 里挑后摇最小的）
      (DISENGAGE, None)      —— 停手、拉开替身差
    """
    if sk is None:
        return DISENGAGE, None

    # 压力不高 = 对方替身还早 → 想怎么打怎么打（用户：「该交技能打伤害时就打伤害」）
    if sub_pressure <= hold:
        return GO, sk

    diff = sub_diff(my_sub_t, opp_sub_t, now, sub_cd=sub_cd)

    # ── 规则 2：我被拿先手（对方替身先好）→ 停止连招、拉开替身差 ──
    # 继续打会露后摇，被再起手就进回合制；对方是高伤害忍者时尤其亏。
    if diff > 0.0:
        # 例外：如果手上这一招本身就是小后摇，打完立刻能走，不算露破绽
        if is_low_recovery(sk) and recovery_of(sk) <= LOW_RECOVERY_MAX:
            return GO, sk
        return DISENGAGE, None

    # ── 规则 1：我领先或持平 → 继续打，但只许小后摇 ──
    if is_low_recovery(sk):
        return GO, sk
    # 换一招小后摇的（后摇最小优先；同后摇时优先名字短的 = attack 最稳）
    low = [c for c in (cands or []) if is_low_recovery(c)]
    if low:
        low.sort(key=lambda c: (recovery_of(c), len(c), c))
        return SWAP, low[0]
    # 一招小后摇的都没有 → 只能停手（这是唯一该走位的情况）
    return DISENGAGE, None
