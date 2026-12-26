"""六个扩展观测维度（obs34 → obs40）。

## 为什么这六个

来自 B 站《火影全基础系统教学》(BV1W7Hh6mEJh) 的大学篇，逐条对应：

| # | 维度 | 视频依据 | 可拿性 |
|---|---|---|---|
| 0 | `opp_prot` 对方保护值等级 0/1/2/3（无/白/黄/红） | 保护值四种：白弹一下 / 黄不弹下落加速 / 红立马落地 / 隐藏扫地保护 | **估算**（从连续受击后的伤害削减比例推） |
| 1 | `self_wall` 我离最近 x 墙（0=贴墙，1=场地正中） | 墙角劣势：对方站你唯一能动方向 | 纯计算（`loc`） |
| 2 | `self_side` 我在哪侧（-1 左 / 0 中 / +1 右） | 板边方向决定可选逃生方向 | 纯计算 |
| 3 | `self_mid` 我是否在中场（1=中场） | 中场：对方活动空间压到最小、尽收眼底 | 纯计算 |
| 4 | `self_state` 我方状态等级 0..3（站立/受击/硬体/金刚体） | 状态等级 站立<受击<硬体<霸体<金刚体<无敌 | **近似**（技能前摇期间=硬体，被击期间=受击） |
| 5 | `opp_walled` 对方是否被压在墙角（1=是） | 压制关系，与「我在哪」是两回事 | 纯计算 |

**"六个"里只有 0 和 4 是估算**，其余四个是 `loc` 的直接函数。用户 m39125 明确要求
「先做六个观测维度，然后采集」，所以这里先把 6 个都落进采集链路，用不上时
（例如 n/a）写 0 而不写 NaN —— 保持维度恒定，避免训练侧再引 NaN 分支。

## 与 obs34 的关系

`obs40 = obs34 ++ [opp_prot, self_wall, self_side, self_mid, self_state, opp_walled]`

**不改 obs34 的语义**（`obs_contract.EXT_DIM=34` 保持），所以 `ckpt/bc_*.pt` 全部仍可加载。
`obs40` 是 `obs_contract` 之外的新布局，只由本模块定义，`to40()` 是唯一构造入口。
"""
import math

SQ2 = math.sqrt(2.0)

# 场地边界：u/v 用 p1/p99 稳健估计（见 train/pos_feat_audit.py 的实测分布）。
#
# ★ 2026-11-12 注意：`v` 的定义已从 `(y+z)/√2` 改成 `z·√2`（见 `uv()` 的说明）。
#   **但 V_LO/V_HI 故意保持不变** —— 这是有意的兼容选择：
#     · 地面帧 y==z，两种写法逐位相同 → 站立/走位时的 `self_mid`/`self_side`
#       与历史数据完全一致，v12 及以前的 ckpt 特征口径不变；
#     · 空中帧以前会把高度算进 v（V_HI=2.19 这头其实就是被击飞混进来的），
#       于是「跳起来」会误命中 `self_mid`；现在不会了，这是本次唯一的语义变化，
#       且只影响 5.8% 的空中帧。
#   如果将来要按「纯地面场地」重定边界，正确值是 **[-3.87, -1.10]**
#   （`field_bounds.json` 的 N/E/W v=−1.097、S v=−3.873），
#   但那会让 `self_mid` 的定义整体平移，必须配套重训，不能偷偷改。
U_MIN, U_MAX = -7.74, 7.74
V_LO, V_HI = -3.86, 2.19

# 中场判定：|u| 与 |v-vmid| 都落在内圈
MID_U = 2.6
MID_V = 0.55 * (V_HI - V_LO) * 0.5

EXT6_NAMES = ["opp_prot", "self_wall", "self_side", "self_mid", "self_state", "opp_walled"]
EXT6_DIM = 6
OBS40_DIM = 34 + EXT6_DIM

# 状态等级（视频：站立 < 受击 < 硬体 < 霸体 < 金刚体 < 无敌）
STATE_STAND, STATE_HURT, STATE_HARD, STATE_DIAMOND = 0, 1, 2, 3

# ★★ 2026-11-13（第十九章）：`self_state` 原来只会输出 0/1/2/3，但实测**恒为 2**
#   （docs/BC_SCORE_FORENSICS.md 17.16：take6 1002 拍里 idx38 只有 2 和 3 两个值，
#   2074/2078 样本是 2）。原因：`atk_hold > 0` 在整个采样里几乎总成立或是唯一分支。
#   而 `age`（距上次我方掉血几拍）是运行时可由 `hp_s`(obs[0]) 逐拍自算的量，
#   且 user m13392 明确「挨打之后角色处于受击状态，不能进行任何操作（除了替身）」
#   → 它是「我现在能不能动」的直接代理，比原来的 0..3 语义更有用。
#
#   四档（互斥，优先级从上到下）：
#     3 = 出招/后摇/连招锁定（`atk_hold`/`combo_lock`）—— 这期间也发不出走位
#     1 = 受击中（age 0..2）：age0 是掉血当拍，1..2 是击退/硬直
#     2 = 倒地/起身（age 3..10）：h9k 实测 move 生效率谷底 13.1%（基线 33.5%）
#     0 = 自由（age 11+ 或拿不到）
SS2_FREE, SS2_HURT, SS2_DOWN, SS2_RECOVER = 0.0, 1.0, 2.0, 3.0
HS2_HI = 2          # age 0..2 → 受击中
DOWN2_HI = 10       # age 3..10 → 倒地/起身
I_SELF_STATE = 34 + 4   # obs40/42 里 self_state 的下标


def self_state_level_v2(age, busy=False, drop_busy=False):
    """我方状态四档（见上方常量注释）。

    `busy` 由调用方给：运行时是 `atk_hold > 0 or combo_lock > 0`，
    建集时是 `why ∈ BUSY_WHY`。两处必须用同一套判据，否则网络会看到
    「同一拍既说在出招又说自由」的自相矛盾样本。

    ★★★ 2026-11-13 深夜（第 11 个静默失效）：`drop_busy=True` 时 busy **不再**返回
    `SS2_RECOVER(3.0)`，而是退回按 age 判档（通常就是 `SS2_FREE(0.0)`）。

    为什么需要这个开关：`busy` 在采集侧来自 `why ∈ BUSY_WHY`，而 BUSY_WHY 里的
    `hold_cast` / `hold_turn` **本身就等于「本拍出了招」**（动作回读），
    所以 `3.0` 这一档是标签泄漏。第二十一章的四轮反事实定案进一步说明：
    旧 col38 在出招帧上是 `{2.0: 91.13%, 3.0: 8.37%}`，而 250/251 个奥义帧是 3.0
    → `col38 == 2.0` 是一个 precision 1.000 的「本拍不是奥义」探测器，
    历史口径上白送 +0.0778 分。

    建集侧对应 `train/build_bc_atk.py --ss2-no-busy`（把 busy 写 0.0）；
    线上必须用同一位，否则**训练集里一帧 3.0 都没有、线上却 98.9% 是 3.0**
    （实测 `.cap/teach-1113-232558-c79a.jsonl` 的 `obs42[38]` 分布
    `{3.0: 396, 0.0: 4}`，而 `data/bc_atk_v18nf_hm79c.npz` 的 col38 是
    `{0.0: 193091, 2.0: 1003, 1.0: 829}`）—— 网络从没见过 3.0，输入分布完全错位。
    """
    if busy and not drop_busy:
        return SS2_RECOVER
    if age is None:
        return SS2_FREE
    try:
        a = int(age)
    except Exception:
        return SS2_FREE
    if a <= HS2_HI:
        return SS2_HURT
    if a <= DOWN2_HI:
        return SS2_DOWN
    return SS2_FREE



def uv(p):
    """(x, y, z) → (u, v)。u = x 横向，v = **z·√2** 地面纵深（不含跳跃高度）。

    ★ 2026-11-12 修：原式 `(y+z)/√2` = `z + h`，把离地高度混进了纵深。
      证据：prog/verify_addr.py 实测被击飞时 self y 2.353→4.192，z 恒 −0.9045；
      走 N/S 时 y、z 同向等量变（prog/calib_yz.py 各 +1.874）。
      地面上 y==z，`z·√2 == (y+z)/√2`，所以**地面帧逐位不变**。
    """
    return float(p[0]), float(p[2]) * SQ2


def _wall_frac(u):
    """离最近 x 墙的距离，0=贴墙，1=正中。钳到 [0,1]。"""
    half = 0.5 * (U_MAX - U_MIN)
    d = min(abs(u - U_MIN), abs(U_MAX - u))
    return max(0.0, min(1.0, d / half))


def _side(u):
    """-1 左半场 / 0 中间带 / +1 右半场。"""
    if u < -0.9:
        return -1.0
    if u > 0.9:
        return 1.0
    return 0.0


def _mid(u, v):
    """1 = 在中场（对方活动空间被压到最小），0 = 不在。"""
    vmid = 0.5 * (V_LO + V_HI)
    return 1.0 if (abs(u) <= MID_U and abs(v - vmid) <= MID_V) else 0.0


def opp_prot_level(hp_frac, prev_hp_frac, dmg_norm, hit_streak):
    """对方保护值等级的**估算**（0 无 / 1 白 / 2 黄 / 3 红）。

    没有内存地址可读（`state_schema.json` 的 `protection_level#58` 只在官方
    protobuf 里，六条判据全灭），所以用可观测代理：

      · `hit_streak`：本次连段内已经打中几次（保护值随连段累积）
      · `dmg_norm`：这一击的伤害占满血比例 —— **被保护值削减后**的值
      · 视频：「站立状态受到的攻击**不进入**保护值」→ 站立起手的第一下不算

    判据（保守，宁可低估）：
      streak <= 1        → 0（还没积起来）
      streak <= 3        → 1（白）
      streak <= 6        → 2（黄）
      否则               → 3（红）
    并用 dmg_norm 做一次修正：单次伤害 < 满血 1.5% 时至少判 2（明显被削减）。

    这不是真值，是**单调代理**。等采集出 obs40 后用 `train/pos_feat_audit.py`
    的同一套 kNN/2σ 判据验证它是否带来增量；没有就删掉这一维。
    """
    lv = 0
    if hit_streak >= 6:
        lv = 3
    elif hit_streak >= 4:
        lv = 2
    elif hit_streak >= 2:
        lv = 1
    if dmg_norm is not None and dmg_norm < 0.015 and hit_streak >= 2:
        lv = max(lv, 2)
    return float(lv)


def self_state_level(atk_hold, hp_dropped, sub_used, ult_active):
    """我方状态等级的**近似**（0 站立 / 1 受击 / 2 硬体 / 3 金刚体）。

    真值同样只在官方 protobuf（`is_free#17 / can_be_move#49 / hold_flag#52`），
    拿不到。可观测代理：

      · `ult_active`（正在放奥义/长按派生）→ 金刚体（视频：「放秘卷/通灵/奥义时也是金刚体」）
      · `atk_hold > 0`（技能前摇/后摇期间）→ 硬体（视频：「技能期间是硬体不是金刚体」）
      · `hp_dropped`（这一拍我方掉血）→ 受击
      · 其余 → 站立

    优先级取最高（金刚体 > 硬体 > 受击 > 站立）。
    """
    if ult_active:
        return float(STATE_DIAMOND)
    if atk_hold and atk_hold > 0:
        return float(STATE_HARD)
    if hp_dropped:
        return float(STATE_HURT)
    return float(STATE_STAND)


def to40(obs34, me, them, hp_frac, prev_hp_frac, dmg_norm, hit_streak,
         atk_hold=0, hp_dropped=False, ult_active=False, self_age=None,
         self_busy=None, drop_busy=False):
    """构造 obs40。`me`/`them` 是 `loc.self` / `loc.opp` 的 (x,y,z)。

    任何一项拿不到就写 0（**不用 NaN**），保证这一维恒定可用；
    真拿不到的信息由 `obs_contract` 的 NaN 机制处理，不在这里重复。

    `self_age` / `self_busy` 传了就用来把 `self_state` 换成四档 v2
    （见 `self_state_level_v2`）；不传则完全保持旧行为（向后兼容旧 ckpt）。
    """
    out = list(obs34)
    if not me or not them or len(me) != 3 or len(them) != 3:
        out.extend([0.0] * EXT6_DIM)
        return out

    mu, mv = uv(me)
    tu, tv = uv(them)

    sw = _wall_frac(mu)
    ow = _wall_frac(tu)
    out.append(opp_prot_level(hp_frac, prev_hp_frac, dmg_norm, hit_streak))
    out.append(sw)
    out.append(_side(mu))
    out.append(_mid(mu, mv))
    if self_busy is None and self_age is None:
        out.append(self_state_level(atk_hold, hp_dropped, None, ult_active))
    else:
        _busy = bool(self_busy) if self_busy is not None else bool(atk_hold)
        out.append(self_state_level_v2(self_age, _busy or bool(ult_active),
                                       drop_busy=drop_busy))
    # 对手被压在墙角：对手贴墙（<0.18）且我离墙更远
    out.append(1.0 if (ow < 0.18 and sw > ow + 0.1) else 0.0)
    return out


def check(obs40):
    """校验 obs40：长度、有限性。返回 (ok, why)。"""
    if obs40 is None:
        return False, "None"
    if len(obs40) != OBS40_DIM:
        return False, "长度 %d != %d" % (len(obs40), OBS40_DIM)
    for i, v in enumerate(obs40):
        try:
            f = float(v)
        except Exception:
            return False, "第 %d 项不可转 float: %r" % (i, v)
        if not math.isfinite(f):
            return False, "第 %d 项非有限: %r" % (i, f)
    return True, "OK"


# ══════════════════════════════════════════════════════════════════════════
# ★★★ obs42：追加「对方浮空/倒地」两维（用户 m39538 要求）
# ══════════════════════════════════════════════════════════════════════════
# 用户原话：
#   「我觉得敌人的倒地状态也可以加入观测维度，应该可以用模型高度来描述，
#     这样有时可以用扫地的技能或平a或通灵密卷来衔接或拉扯」
#
# ## 为什么用高度
#
# 坐标系是 `u = x`（横向）、`v = (y+z)/√2`（水平行进）、`height = (y−z)/√2`
# （见 `docs/COORD_FINAL.md`）。**站立时我方 y == z → height = 0**，
# 一旦被击飞 height 立刻变正（实测 `pos_live.read()['hopp']`：
# 站立 0.0707 → 被击飞 0.4879）。
#
# ## 为什么是两维不是一维
#
# 高度本身**分不出「站着」和「躺着」**——两者都在地面（height ≈ 0）。
# 视频里的「倒地」是浮空结束 → 落地 → 躺一会儿 → 起身。
# 所以第二个维度要带**时间记忆**：最近 airborne 过、现在回到地面 = 倒地。
#   · `opp_height`  连续量，模型离地高度（归一化到 0..1，按 HEIGHT_MAX=3.0 钳）
#   · `opp_air_lv`  离散量：0 = 地面静止/站立，1 = 浮空，2 = 倒地（刚落地）
#
# ⚠ `opp_air_lv` 依赖上一拍的高度（`height_hist`），所以 `to42()` 必须
#   按拍序调用一次；离线建集时从日志的 `loc.opp` 序列重建即可。
#   这是**因果无关**的：用的是「我刚才观察到的高度」，不是未来信息。
HEIGHT_MAX = 5.0        # 归一化上限（实测击飞峰值 3.95，留余量）
# ══════════════════════════════════════════════════════════════════════
# ★★ 2026-11-09：坐标换了真源，下面这条双判据的**前提被推翻**，判据随之收紧
# ══════════════════════════════════════════════════════════════════════
# 旧的那一整套（AIR_HARD=1.00 + AIR_RISE=0.60 相对基线 + `baseline` 单调不升）
# 是为了对付**渲染 y 差**这个替代品：它把「模型显示高度」混进了「碰撞高度」，
# 于是骑鸟的迪达拉待机就在 0.0707↔0.4914 之间周期性起伏（39.9% 帧 ≥0.22），
# 只能靠「相对自己的地面基线抬升 0.60」来把这种起伏和真击飞区分开。
#
# 现在 `pos_live` 走 `KHTransform.m_position` 的 Q32.32 定点，中分量是**真离地高度**
# （见 `docs/COORD_Q32.md`、`transform.py`）。实测（_tf5.py，20 s / 242 采样）：
#     self   min 0.0000  p50 0.0000  p99 0.0000  max 0.0000   ==0 的 242/242
#     opp    min 0.0000  p50 0.0000  p99 0.0000  max 0.0000   ==0 的 242/242
# 即**待机噪声严格为零**，不存在需要「相对基线」去抖的浮动。真击飞的样子
# （_tf4.py，summon 贴身 + skill1，每 0.12 s 采样）：
#     t 0.49 → 1.067 | 0.86 → 2.506 | 1.22 → 3.697（峰）| 1.71 → 1.366 | 1.96 → 0.461
# 所以判据可以退回最朴素的形式：
#   · `AIR_HARD = 0.45` —— 待机恒 0，0.45 远高于噪声、又低于击飞起跳段；
#   · `AIR_RISE = 0.35` —— 仅作兜底（例如站在平台上，基线不是 0）；
#   · `baseline` 逻辑**保留但不再关键**（地面帧实测都是 0，baseline 锁在 0）。
# 保留旧常量名与 `AirTracker` 接口是为了不动 `autoplay`/`build_bc` 的调用点。
AIR_HARD = 0.45         # 绝对硬门（真高度：待机严格 0，击飞起跳即 ≥0.6）
AIR_RISE = 0.35         # 相对基线抬升门（兜「站在平台上」这类非零基线）
BASELINE_N = 8          # 地面基线取最近多少拍的最小值
GROUND_MAX = 0.12       # 兼容旧调用，未再用于判级
LAND_MEM_TICKS = 8      # 落地后记忆多少拍还判「倒地」（0.8 s @10 Hz）

EXT8_NAMES = EXT6_NAMES + ["opp_height", "opp_air_lv"]
EXT8_DIM = EXT6_DIM + 2
OBS42_DIM = 34 + EXT8_DIM

AIR_GROUND, AIR_UP, AIR_DOWN = 0.0, 1.0, 2.0
AIR_NAME = {AIR_GROUND: "GROUND", AIR_UP: "UP", AIR_DOWN: "DOWN"}


def height_of(p):
    """(x, y, z) → 离地高度 height = (y − z)/√2。"""
    return float(p[1] - p[2]) / SQ2


def air_level(height, was_air, land_age, baseline=None):
    """浮空/倒地等级（相对基线版）。

    height   本拍离地高度
    was_air  上一拍是否在浮空（本函数返回的 1）
    land_age 距离上一次「从浮空回到地面」过了几拍（None = 还没落地过）
    baseline 该角色**站在地面时**的高度基线（会飞的忍者不是 0）

    判据顺序：绝对硬门 → 相对抬升 → 落地记忆 → 地面。
    `AIR_HARD / AIR_RISE` 的实测依据见模块上方注释（待机 ≤0.49 / 击飞 ≥1.0）。
    """
    b = 0.0 if baseline is None else float(baseline)
    if height >= AIR_HARD or (height - b) >= AIR_RISE:
        return AIR_UP
    if was_air:
        # 上一拍还在空中、这一拍回到地面 → 落地瞬间（倒地起始）
        return AIR_DOWN
    if land_age is not None and 0 <= land_age < LAND_MEM_TICKS:
        return AIR_DOWN
    return AIR_GROUND


class AirTracker(object):
    """跨拍维护「上一拍是否浮空 / 落地过了几拍 / 地面高度基线」。

    ★ 2026-11-08：加 `baseline`。原版没有基线，用绝对 0.22 判浮空，
      把迪达拉 0.49 的待机起伏全判成浮空（实测 39.9%）。

    ★★ 基线必须**单调不升**：第一版用「最近 8 拍的最小值」，实测攻击段
      baseline 从 0.0707 爬到 **0.3230** —— 因为连续浮空/倒地期间窗口里
      根本没有地面帧，最老的 0.07 被挤出去了。基线一上漂，相对判据就失效
      （需要 height ≥ baseline+0.60 才算浮空，等于把大浮空也漏掉）。
      现在改成 running min：只在判为地面的拍 `baseline = min(baseline, h)`，
      永不回升。这样「这个忍者踩地到底多高」一旦学到就锁死。
    """

    def __init__(self):
        self.was_air = False
        self.land_age = None
        self.baseline = None

    def step(self, height):
        if height is None:
            return AIR_GROUND, 0.0
        b = self.baseline if self.baseline is not None else 0.0
        lv = air_level(height, self.was_air, self.land_age, baseline=b)
        if lv == AIR_UP:
            self.was_air = True
            self.land_age = None
        else:
            if self.was_air:
                self.land_age = 0              # 刚落地
            elif self.land_age is not None:
                self.land_age += 1
            self.was_air = False
            # ★★ 2026-11-12 修：baseline 必须**钳在 [0, GROUND_MAX]**
            #   旧版是「running min，只降不升」，一旦读到负高度（实测
            #   `loc.opp` 高度 min = -1.061，坐标在翻转/贴墙时会出现），
            #   baseline 就永远锁在负值上；之后**每一个地面帧**
            #   `0 - (-1.06) = 1.06 >= AIR_RISE(0.35)` 都判成浮空。
            #   实测 h5a 2376 拍里 `opp_air_lv == 1` 占 80%，而原始高度
            #   >=0.45 的只有 45.1% —— 一半以上是地面帧被误判成浮空。
            #   既然「待机噪声严格为零」（见模块上方 2026-11-09 那段实测：
            #   self/opp 各 242/242 帧恒 0），基线就没有理由为负。
            if -GROUND_MAX <= height <= GROUND_MAX:
                hb = max(0.0, min(GROUND_MAX, float(height)))
                self.baseline = hb if self.baseline is None else min(self.baseline, hb)
        h = max(0.0, min(HEIGHT_MAX, height)) / HEIGHT_MAX
        return lv, h

    def reset(self):
        self.was_air = False
        self.land_age = None
        self.baseline = None


def to42(obs34, me, them, hp_frac, prev_hp_frac, dmg_norm, hit_streak,
         atk_hold=0, hp_dropped=False, ult_active=False,
         opp_air_lv=None, opp_height=None, self_age=None, self_busy=None,
         drop_busy=False):
    """构造 obs42 = obs40 ++ [opp_height, opp_air_lv]。

    最后两项由调用方用 `AirTracker.step()` 算好传进来（需要跨拍状态）；
    不传就写 0（与 obs40 的「拿不到写 0」同一条规则）。
    `self_age` / `self_busy` / `drop_busy` 透传给 to40（v2 的 self_state 四档，
    以及 `--ss2-no-busy` 对应的去泄漏位）。
    """
    out = to40(obs34, me, them, hp_frac, prev_hp_frac, dmg_norm, hit_streak,
               atk_hold=atk_hold, hp_dropped=hp_dropped, ult_active=ult_active,
               self_age=self_age, self_busy=self_busy, drop_busy=drop_busy)
    # to40 在 me/them 缺失时只 extend 了 6 个 0，这里再补 2 个
    while len(out) < OBS40_DIM:
        out.append(0.0)
    h = 0.0
    if opp_height is not None:
        h = max(0.0, min(HEIGHT_MAX, float(opp_height))) / HEIGHT_MAX
    out.append(h)
    out.append(float(opp_air_lv) if opp_air_lv is not None else 0.0)
    return out


def check42(obs42):
    """校验 obs42。"""
    if obs42 is None:
        return False, "None"
    if len(obs42) != OBS42_DIM:
        return False, "长度 %d != %d" % (len(obs42), OBS42_DIM)
    for i, v in enumerate(obs42):
        try:
            f = float(v)
        except Exception:
            return False, "第 %d 项不可转 float: %r" % (i, v)
        if not math.isfinite(f):
            return False, "第 %d 项非有限: %r" % (i, f)
    return True, "OK"
