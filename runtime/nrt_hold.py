"""nrt_hold.py —— 长按派生动作在**现有设备协议原语**上的实现

为什么需要这一层：`device/nrtact.c` 的 27 槽版本要重新交叉编译才能上设备，
但设备上现成的协议原语已经够表达「长按」：

    tap <btn>          按下-g_hold_ms(55ms)-松开      = 短按
    hold <btn>         按下不放
    release            松开当前按住的键
    combo <btn> <ms>   按下-按住 ms 毫秒-松开          = 长按

所以「一技能短 + 二技能长 900ms」= `tap 1` → sleep(300ms) → `combo 2 900`。
这条路径**不需要重编译**，先跑通它把数据采起来；编译好的 27 槽版本只是
把这条序列在设备侧做（少两次往返、时序更稳）。

★ 三种奥义与两种长按平 a 的规格来自用户 2026-11-07 口述（见 nrt_actions.HOLD_SPEC），
  实测确认：ult_a / ult_c 各扣 4 点，skill3 短按 / c3c2 / c3a 都不扣点。
"""
import time

import nrt_actions as A

# ★★ 两套编号必须分清（踩过一次：Δ=0 以为奥义不触发，其实按键号错了）
#
#   nrt_actions 的**动作索引**：attack=9 skill1=10 skill2=11 skill3=12 ...
#   设备协议的**按钮号**：      0=普攻 1=一技 2=二技 3=三技 4=替身 5备用 6通灵 7密卷
#
# `nrtact` 的 `tap/hold/combo` 吃的是**按钮号**，`nrt_actions.HOLD_SPEC` 里存的是
# **动作索引**。两者差一个固定偏移 9（`do_btn_down(b)` 的 `b = best - 9`）。
BTN0 = A.ATTACK          # 9 —— 动作索引的起点


def dev_btn(action_idx):
    """动作索引（9..16）→ 设备按钮号（0..7）"""
    b = action_idx - BTN0
    if not (0 <= b < 8):
        raise ValueError("不是单键动作：%d" % action_idx)
    return b


# ★ 抬杆后到下一次按下摇杆之间的空档。
#
#   ★★ 2026-11-08 从 0.32 改成 0.50（_mv2.py，现场实测位移量，方向 2/6/0/4 轮转）：
#
#       gap 0.30   ok 2/4   moves [0.0, 2.6, 0.0, 1.8]
#       gap 0.50   ok 4/4   moves [2.52, 2.49, 1.72, 1.85]
#       gap 0.80   ok 4/4   moves [2.62, 2.60, 1.84, 1.83]
#       gap 1.20   ok 4/4   moves [2.48, 2.51, 1.75, 1.79]
#
#   → **0.32 正好落在临界区**：抬杆后立刻重按，游戏有约一半概率不认这次
#     `finger_down`（tracking id 已换新，但触点在游戏侧被丢弃），此后所有
#     `move`/`act1 <dir>` 全部无效。这就是采集日志里 `stick_reset` 反复出现的
#     真机制：feed_move 记「按了没动」→ _frozen 涨到 4 → 抬杆重来 → 又丢 → 循环。
#
#   为什么不是「更大更好」：抬杆期间不能走位，0.5 s 已经是 5 拍决策周期的代价；
#   而且 `_mv2.py` 的另一组结论是「**不松杆直接改向 8/8 全效**」——
#   所以首选策略始终是「尽量不要抬杆」，这里的 0.50 只是兜底下限。
RELEASE_GAP = 0.50

# ★ 需要通过 `act1` 下发、但要求摇杆静止的动作索引。
#   来自 models/skill_stick.json：skill3 按住 1/5、松开 5/5；skill2 按住会
#   被摇杆推走 2.89~3.30 身位（距离全错）。skill1/c3a 伤害不受影响，
#   但同样享受「起手干净」——代价只有 0.32 s，可以接受。
NEEDS_STILL_STICK = frozenset([A.ATTACK, A.ATTACK + 1, A.ATTACK + 2, A.ATTACK + 3])

# 前置短按与长按之间的间隔（用户测出来的值，见 HOLD_SPEC）
def spec_of(idx):
    """动作索引（22..26）→ (前置键 or None, 长按键, 长按毫秒, 间隔毫秒, 是否奥义)"""
    if not (A.FIRST_HOLD <= idx < A.NUM_ACTIONS):
        raise ValueError("不是长按派生动作：%d" % idx)
    return A.HOLD_SPEC[idx - A.FIRST_HOLD]


def fire(act, idx, scale=1.0, gap_ms=None):
    """在现成原语上执行一个长按派生动作。

    act: nrtnet.ActClient
    idx: 22..26
    scale: 时序缩放（1.0 = 实测值；调试时 1.2 更宽松）
    gap_ms: 覆盖「前置短按 → 长按」的间隔；实测 150 / 300 都能触发
    """
    pre, btn, hold, gap, is_ult = spec_of(idx)
    g = gap if gap_ms is None else gap_ms
    if pre is not None:
        act.send("tap %d" % dev_btn(pre))
        time.sleep(max(0.0, g * scale) / 1000.0)
    act.send("combo %d %d" % (dev_btn(btn), int(hold * scale)))


def fire_sync(act, idx, settle=0.05):
    """同上，执行完再等 settle 秒，便于紧接着读 orbs。"""
    fire(act, idx)
    time.sleep(settle)


def release_stick(act, gap=None):
    """抬摇杆并留出空档。任何「需要干净起手」的动作下发前都应该调它。

    ★★ 2026-11-08 实测（models/skill_stick.json，各 5 次，起手 0.5~1.1 身位）：

        act      mode       n  hit      dmg      起手后 dist 变化
        skill3   release    5    5   0.6191     1.34~1.36
        skill3   held       5    1   0.1186     **3.72~3.85（冲过头）**
        skill1   release    5    5   0.6218     0.19~0.46
        skill1   held       5    5   0.6342     0.39~0.47
        skill2   release    5    5   0.2466     0.12~0.96
        skill2   held       5    5   0.2598     **2.89~3.30（被摇杆推走）**
        c3a      release    5    5   0.6348     0.77~0.96
        c3a      held       5    5   0.6402     0.31~0.82

    → `skill3` 按住摇杆出招 **1/5**，松开 **5/5**；其余三招伤害不受影响，
      但 skill2 会被摇杆推走 3 个身位（后续距离全错）。
      所以不是「长按派生特有」，**所有冲刺型技能都要求摇杆静止**。

    `_pr5.py` 实测：`act1 8` 之后立刻重按（无空档）12 次里丢一半位移；
    留 0.30 s 空档 12/12 正常。

    ★ 2026-11-10：改发 `move 8`（= `do_move(NRT_MOVE_STILL)` 直接
      `finger_up(0)`）。`act1 8` 走 `do_index(8)`，先 `do_move(8)` 再
      `do_btn_up()`，语义等价但多绕一层；用 `move 8` 更直白，且和
      `press()` 里新增的 `move <dir>` 走位原语配套（同一槽位状态机）。
    """
    try:
        act.send("move 8")
        time.sleep(RELEASE_GAP if gap is None else float(gap))
    except Exception:
        pass


def press(act, idx, release_after=None):
    """★ 统一动作分发入口 —— 全项目所有「下发一个动作索引」都应该走这里。

    原因：设备侧 `nrtact` 的 `do_index()` 还是 22 槽版本（云端没有 NDK 编译不了
    27 槽），所以 `act1 22` 到 `act1 26` 发下去**会被忽略**。但长按派生动作
    可以用现成原语拼出来（见模块头注释），于是：

        idx 0..21   → act1 <idx>              （设备原生支持）
        idx 22..26  → tap 前置 + combo 长按    （本模块拼出来）

    这样 `nrt_actions.NUM_ACTIONS=27` 在采集/推理/回放全链上都成立，
    不依赖设备二进制升级。

    release_after: 若给秒数，执行完按住摇杆 idx 这么久的动作后松开。
                   仅对 0..7 移动有意义（沿用旧行为）。
    """
    a = int(idx)
    if a >= A.FIRST_HOLD:
        # ★★ 2026-11-08 修（用户 m41738 那条线的延续）：长按派生动作前**必须先抬摇杆**。
        #
        #   现象：8 局采集（teach-1108-143850-obs42a）里 c3La 15 次全 0 伤害，
        #   而 dist 0.58~1.44、dot 0.96~1.00 全都落在 lp_cal 的命中范围内。
        #   对照实验 runtime/_hs.py（各 6 次，models/hold_stick.json）：
        #
        #     c3La 摇杆松开 6/6 命中 0.7502   |  摇杆按住 0/6 命中 0.0000
        #     c1La 摇杆松开 6/6 命中 0.7285   |  摇杆按住 4/6 命中 0.2394（且每次只有一半伤害）
        #
        #   机制：`HOLD_SPEC` 里 c3La = tap 3 + combo 0 900，c1La = tap 1 + combo 0 900
        #   —— 前置都是**冲刺技能**，冲刺判定只看起手瞬间的朝向；摇杆这时还按着，
        #   游戏把这次技能当成「走路中出招」，方向被摇杆改写 → 冲出去打空。
        #   而 `do_move()` 在 nrtact.c:219-248 只在 dir==8 时 `finger_up(0)`，
        #   所以只要调用方最后一拍是 move_*，摇杆就一直按着。
        #   抬杆后还必须留 ~0.32 s 空档（_pr5.py 实测：不留空档直接重按，12 次里丢一半）。
        release_stick(act)
        fire(act, a)
        # ★ CD 面板记账（models/cd_usage.json）：走 combo 路径时 nrtnet.send()
        #   只会看到 "tap 1"/"combo 2 900"，认不出是哪个动作，所以这里补记一次。
        #   不补的话 pick_skill 的 cooldown 闸门对奥义完全失效（可无限重复选）。
        try:
            act.note_action(a)
        except Exception:
            pass
        return
    if a in NEEDS_STILL_STICK:
        release_stick(act)
    act.send("act1 %d" % a)
    if release_after:
        time.sleep(release_after)
        act.send("act1 8")


if __name__ == "__main__":
    import sys
    import nrtnet
    import orb_mem

    which = int(sys.argv[1]) if len(sys.argv) > 1 else 22
    c = nrtnet.ActClient()
    before = orb_mem.get(force=True)
    print("[hold] 动作 %s(%d)  起 orbs=%s" % (A.name_of(which), which, before))
    fire_sync(c, which, settle=0.10)
    time.sleep(1.6)
    after = orb_mem.get(force=True)
    print("[hold] 终 orbs=%s  Δ=%s  (is_ult=%s, 期望 Δ=%s)"
          % (after, None if (before is None or after is None) else after - before,
             A.is_ult(which), -A.ULT_COST if A.is_ult(which) else 0))
    c.close()
