"""obs_contract.py —— 观测契约的唯一权威（24 维主契约 + 32 维兼容视图）

背景：项目里曾同时存在两套观测，谁也不认谁
------------------------------------------------
| 文件                      | 维度 | 数据源                |
|---------------------------|------|-----------------------|
| runtime/nrt_env.py        |  24  | 内存                  |
| runtime/nrt_obs.numeric32 |  32  | 截图管线              |
| train/build_bc.py         |  24  | .cap/*.jsonl          |
| train/train_bc.py         | 32+图| data/demos/*.npz      |
| train/train_ppo.py        |  24  | NrtEnv                |
| runtime/agent.py          | 32+图| nrt_obs + ONNX        |

结果：`train_ppo`（24 维）训出来的权重，`agent.py`（32 维+图像）喂不进去，
反之 `bc22.onnx` 也只能被 `agent.py` 用。两边都没有转换函数。

本模块定死一件事
----------------
**24 维（nrt_env.STATE_KEYS）是主契约。** 其它视图都是它的投影：

  * `to_num32(state24, st, loc)` —— 把 24 维投到 `numeric32` 的 32 维布局，
    供 `models/bc22.onnx` 这类按 32 维录入训练的旧权重继续可用。
  * `from_env(env)` —— 直接从 NrtEnv 取一帧 (obs24, st, loc) 并投影。

为什么不是「把 32 改成 24」
--------------------------
`bc22.onnx` 是已训练好的产物（val_acc 0.914），输入签名固定为
`num [batch,32]` + `img [batch,3,90,160]`。改它的输入维度等于作废旧权重。
所以方向是「24 是源头，32 是派生」，而不是反过来。

已知不一致（必须在投影里显式处理，不能默默传）
----------------------------------------------
1. **dist 量纲**：24 维的 v[19] 是 `dist / DIST_NORM`（0..1 连续），
   而 32 维的 v[13] 历史上是「裸 dist 直接 clip 到 1」。
   投影时用 `dist_raw / 1.0` 再 clip —— 但更准确的做法是乘回 DIST_NORM。
   这里选后者并在下面写清楚。
2. **self_y/opp_y 的含义**：24 维现在是「场地包围盒归一化的地面纵深 v」，
   32 维历史上是「屏幕像素归一化 y」。语义不同，模型若曾学过会在换设备时偏。
   投影时**照原样传**，因为旧权重就是在这个语义上训的；
   新训练一律用 24 维，不要再用 32。
3. **facing**：32 维是布尔（对手在右=1），24 维的 v[20] 是方位角 cos。
   投影时转成 `cos > 0`。

用法
----
    import obs_contract as OC
    num32 = OC.to_num32(obs24, st, loc)      # 旧 ONNX 用
    ok, why = OC.check(obs24)                # 采集前体检
"""
import numpy as np

# 24 维下标（必须与 nrt_env.STATE_KEYS 一致）
I_HP_S = 0
I_HP_O = 1
I_HP_D = 2
I_CH_S = 3
I_CH_O = 4
I_IN_RANGE = 5
I_SUB_RDY = 6
I_SUB_CD = 7
I_BTN_A = 8
I_BTN_1 = 9
I_BTN_2 = 10
I_BTN_3 = 11
I_BTN_SUB = 12
I_ITEM_SUMMON = 13
I_ITEM_SCROLL = 14
I_SELF_U = 15
I_SELF_V = 16
I_OPP_U = 17
I_OPP_V = 18
I_DIST = 19
I_REL_COS = 20
I_REL_SIN = 21
I_OPP_PROTECT = 22
I_NO_HIT = 23

STATE_DIM = 24
NUMERIC_DIM = 32

# ---------------------------------------------------------------- 扩展视图（34 维）
# ★ 2026-11-06 实测动机：24 维里**没有任何一维携带 CD 状态**，而
# `pick_skill()` 的决策依赖 `self.last[nm]`（这招 CD 好没好）。同一个观测
# 因此对应两种标签（CD 好 → 出招；CD 没 ready → 走位），BC 学到的是噪声。
#
# 用 62 个 teach 日志 / 12216 个攻击样本量化「加上 CD 就绪集」的收益
# （距离用 8 档带，CD 用采集期的 COOLDOWN_INF 按时间线重建）：
#
#   H(action)                     3.181 bit
#   H(a | dist桶)                 2.835   MI = 0.346
#   H(a | dist桶, CD就绪集)        1.662   MI = 1.518   ← 提升 4.4 倍
#   H(a | dist桶, orbs, CD就绪集)  1.633   MI = 1.548
#
# 留出验证（一半训练一半测试，规则分类器「桶内取多数类」）：
#   dist桶               acc 0.254（8 组）
#   dist桶 + CD就绪集     acc 0.504（461 组）   ← 翻倍
#   训练集多数类基线       0.210
#
# 所以扩展视图是**证据支持**的，不是凭感觉加维度。注意它只加「就绪位」，
# 不加「剩余秒数」—— 剩余秒数在采集期被无尽火力压成 0.7~1.2 s 的退避，
# 不含游戏语义；就绪位才是决策真正用到的那一位。
CD_SKILLS = ("attack", "skill1", "skill2", "skill3",
             "c1a", "c1c2", "c2a", "c3c2", "c3a", "scroll")
I_CD_BASE = STATE_DIM          # 24
EXT_DIM = STATE_DIM + len(CD_SKILLS)   # 34（**保持不变**，已有 34 维数据与
                                       # `ckpt/bc_atk_34.pt` 都基于它）
# ★ 2026-11-06：替身（sub）单独追加一位，得到 35 维视图。
# 为什么不能混进 CD_SKILLS 那 10 位：那 10 位的语义是「CD 好了就可以选它打」，
# 而替身是「正在挨打 + CD 好了 + 有奥义点」才放的反应技（用户 m33044 规则 +
# `runtime/sub_reactive.py` 实测：挨打时按 → orbs −1 / 位移 5.845；木桩场站着
# 按 6 次 → orbs 与位置全 0）。语义不同，必须单独一位。
# **不动 EXT_DIM** 是为了让 34 维的老数据和老权重继续可用 —— 35 维是新视图。
I_SUB_READY = EXT_DIM           # 34
EXT_DIM_SUB_READY = EXT_DIM + 1  # 35（仅替身就绪位；带子技能 8 维的 43 维见 obs_sub.EXT_DIM_SUB）
SUB_CD = 15.0                   # 官方数值（用户 m33044 给）
SUB_ORB_COST = 1                # 消耗 1 个奥义点
SUB_HIT_DROP = 0.006            # 血量比例掉这么多才算「正在挨打」

# 24 维里「位置类」的下标 —— 这些位置为 NaN 表示坐标源失效，该帧不可用于训练
POS_IDX = (I_IN_RANGE, I_SELF_U, I_SELF_V, I_OPP_U, I_OPP_V,
           I_DIST, I_REL_COS, I_REL_SIN)


def _f(x, default=0.0):
    try:
        v = float(x)
        if v != v:          # NaN
            return default
        return v
    except Exception:
        return default


def check(obs24):
    """体检一帧 24 维观测。返回 (ok, 说明)。

    用途：采集循环里每帧调一次，坏帧直接丢，不要落盘污染数据集。
    旧实现把 NaN 悄悄变成 1.0，训完才发现模型在学假数据。
    """
    a = np.asarray(obs24, dtype=np.float32).ravel()
    if a.shape[0] != STATE_DIM:
        return False, "维度 %d != %d" % (a.shape[0], STATE_DIM)
    bad = [i for i in POS_IDX if a[i] != a[i]]
    if bad:
        return False, "位置类维度为 NaN: %r（坐标源失效）" % (bad,)
    if not np.all(np.isfinite(a)):
        return False, "存在非有限值"
    if a[I_HP_S] < 0 or a[I_HP_S] > 1.0001 or a[I_HP_O] < 0 or a[I_HP_O] > 1.0001:
        return False, "血量越界"
    return True, "ok"


def to_num32(obs24, st=None, loc=None, dist_norm=None):
    """24 维 → 32 维（`nrt_obs.numeric32` 布局），供旧 ONNX 使用。

    布局回忆（nrt_obs.py:307）：
      [0] hp_self [1] hp_opp [2] chakra_self [3] chakra_opp/4
      [4..8] 按钮就绪 [9] self_x [10] self_y [11] opp_x [12] opp_y
      [13] dist [14] facing [15] 通灵就绪 [16] 密卷就绪 [17..31] 保留 0
    """
    a = np.asarray(obs24, dtype=np.float32).ravel()
    v = np.zeros(NUMERIC_DIM, np.float32)
    if a.shape[0] != STATE_DIM:
        return v
    v[0] = _f(a[I_HP_S])
    v[1] = _f(a[I_HP_O])
    v[2] = _f(a[I_CH_S]) * 4.0                 # 32 维用 0..4 的原始点数
    v[3] = _f(a[I_CH_O])                       # 32 维已经是 /4
    for i, k in enumerate((I_BTN_A, I_BTN_1, I_BTN_2, I_BTN_3, I_BTN_SUB)):
        v[4 + i] = 1.0 if _f(a[k]) > 0.5 else 0.0
    v[9] = _f(a[I_SELF_U])
    v[10] = _f(a[I_SELF_V])
    v[11] = _f(a[I_OPP_U])
    v[12] = _f(a[I_OPP_V])
    # dist：24 维是「地面距离 / 场地对角线」，32 维历史上是裸 clip。
    # 这里还原成裸值再 clip，保持与旧训练分布一致。
    d = _f(a[I_DIST], 0.0)
    if dist_norm:
        d = d * float(dist_norm)
    v[13] = float(np.clip(d, 0.0, 1.0))
    v[14] = 1.0 if _f(a[I_REL_COS], 1.0) > 0.0 else 0.0
    v[15] = 1.0 if _f(a[I_ITEM_SUMMON]) > 0.5 else 0.0
    v[16] = 1.0 if _f(a[I_ITEM_SCROLL]) > 0.5 else 0.0
    return v


def from_env(env):
    """从 NrtEnv 取一帧并投影。返回 (obs24, num32, st, loc)。"""
    obs, st, loc = env.observe()
    try:
        import nrt_env as _E
        dn = getattr(_E, "DIST_NORM", None)
    except Exception:
        dn = None
    return obs, to_num32(obs, st, loc, dist_norm=dn), st, loc


def sub_ready(last, now, orbs, hp_s, hp_prev, cd=SUB_CD, cost=SUB_ORB_COST,
              drop=SUB_HIT_DROP):
    """替身能不能放（0/1）。三个条件缺一不可，全部来自用户 m33044 的规则。

    ① **正在挨打**：`hp_prev - hp_s >= drop`。这条最容易被写错 —— 用户说的是
       「受到攻击后浮空状态下可以释放」，不是「血量低于某值」，所以判据必须是
       **掉血这件事正在发生**，而不是血少。
    ② CD 好了：`now - last["sub"] >= cd`（官方 15 s）。
    ③ 还有奥义点：`orbs >= cost`（消耗 1 颗）。

    另有一条规则**当前无法判定**，所以没写进来：用户说「被抓取时不可释放」。
    `FighterState` 里没有「被抓」这个字段（有 `can_be_caught`，但那表示
    「能不能被抓」），要等活的 `AgentInferState` 拿到 `cur_skill.attackType`
    才能区分。在那之前，被抓时按替身会**失败但不扣资源**，无害。
    """
    if hp_s is None or hp_prev is None:
        return 0.0
    if (hp_prev - hp_s) < drop:
        return 0.0
    if orbs is None or orbs < cost:
        return 0.0
    if (now - (last or {}).get("sub", -1e9)) < cd:
        return 0.0
    return 1.0


# ★ 2026-12-12：CD 就绪位现在可以吃**真值**（`runtime/cd_live.py` 直读内存里的
#   SkillModel），不再是自算。两条来源共存，优先级从高到低：
#     ① `snap`（cd_live.read() 的一帧快照）→ 直接取 `ready`
#     ② `last` + `cd_of`（老自算，无尽火力下的经验值）
#   保留②是为了「内存读失败/练习场以外」时仍能出观测，不让采集断流。

# 连招变式 → 主技能槽。依据 `runtime/action_mirror.py:52-55` 实测落点：
#   17 c1a → {4, 38}（一技能短接普攻）/ 18 c1c2 → {4, 37}（一技能二式）
#   19 c2a → 二技能起手 / 20 c3c2 → {4, 39}（三技能二式）/ 21 c3a → 三技能
# 这些变式**没有独立 CD**，共用主技能的冷却；因此就绪位跟着主技能槽走。
VARIANT_OF = {"c1a": "skill1", "c1c2": "skill1", "c2a": "skill2",
             "c3c2": "skill3", "c3a": "skill3"}


def cd_bits_from_snap(snap, side="self"):
    """从 `cd_live.read()` 的快照取 10 个就绪位（True/False/None）。

    snap 形如 `{'ok':True, 'self':{'skill1':{'ready':True,...}, ...}, 'opp':{...}}`。
    返回长度 len(CD_SKILLS) 的 list，取不到的槽为 None（调用方回落自算）。
    """
    if not isinstance(snap, dict) or not snap.get("ok"):
        return [None] * len(CD_SKILLS)
    side_map = snap.get(side) or {}
    out = []
    for nm in CD_SKILLS:
        key = VARIANT_OF.get(nm, nm)
        v = side_map.get(key)
        if not isinstance(v, dict) or "ready" not in v:
            out.append(None)
        else:
            out.append(bool(v["ready"]))
    return out


def cd_ready(obs24, last, now, cd_of=None, orbs=None, hp_s=None, hp_prev=None,
             snap=None, side="self"):
    """把 24 维扩展成 34 维：后 10 位是 10 个招式的「CD 就绪」布尔。

    参数
    ----
    obs24 : array(24)      已有观测
    last  : dict           招式名 -> 上次施放的时刻（秒），来自 `Expert.last`
    now   : float          当前时刻（秒）
    cd_of : callable|None  `cd_of(nm) -> 秒`；为 None 时按无尽火力的
                           `COOLDOWN_INF` 取值（采集期实际条件）
    orbs/hp_s/hp_prev     给 `to_sub()` 用；这里忽略，仅为签名统一
    snap  : dict|None      `cd_live.read()` 的快照 —— **有真值时优先用真值**
    side  : 'self'|'opp'   取快照的哪一侧（默认我方；对手观测用 'opp'）

    返回 array(34)，前 24 位原样、后 10 位 1.0/0.0。
    """
    if cd_of is None:
        def cd_of(nm):
            return {"skill1": 0.70, "skill2": 0.90, "skill3": 0.70,
                    "c1a": 0.70, "c1c2": 0.80, "c2a": 0.80,
                    "c3c2": 1.00, "c3a": 1.00, "scroll": 1.20,
                    "attack": 3.40}.get(nm, 0.60)
    a = np.asarray(obs24, dtype=np.float32).ravel()
    out = np.zeros(EXT_DIM, np.float32)
    out[:min(a.shape[0], STATE_DIM)] = a[:STATE_DIM]
    last = last or {}
    live = cd_bits_from_snap(snap, side) if snap else [None] * len(CD_SKILLS)
    for i, nm in enumerate(CD_SKILLS):
        if live[i] is not None:
            out[I_CD_BASE + i] = 1.0 if live[i] else 0.0
            continue
        prev = last.get(nm, -1e9)
        out[I_CD_BASE + i] = 1.0 if (now - prev) >= cd_of(nm) else 0.0
    return out


def cd_ready_live(obs24, snap, side="self"):
    """只要真值的便捷入口：真值缺失的槽记为 0（不可用，保守）。

    接采集/推理主循环时用它更清楚 —— 不想让「读不到」被自算掩盖。"""
    a = np.asarray(obs24, dtype=np.float32).ravel()
    out = np.zeros(EXT_DIM, np.float32)
    out[:min(a.shape[0], STATE_DIM)] = a[:STATE_DIM]
    for i, v in enumerate(cd_bits_from_snap(snap, side)):
        out[I_CD_BASE + i] = 1.0 if v else 0.0
    return out


def sub_ready_live(snap, side="self"):
    """替身槽的真值就绪（cd_live 的 'sub' 槽）。读不到返回 None。"""
    if not isinstance(snap, dict) or not snap.get("ok"):
        return None
    v = (snap.get(side) or {}).get("sub")
    if not isinstance(v, dict) or "ready" not in v:
        return None
    return bool(v["ready"])


def to_sub(obs34, last, now, orbs, hp_s, hp_prev, snap=None, side="self"):
    """34 维 → 35 维：末尾追加「现在能不能替身」。

    `snap` 给定时，若快照里 sub 槽读得到就**用真值**（CD 部分不再自算）；
    挨打/奥义点这两条仍然要外部判断，因为它们是「该不该按」而不是「能不能按」，
    真值只回答 CD。所以语义是：真值 ready=False → 一定 0；
    真值 ready=True 时还要过 `sub_ready()` 的「正在挨打 + 有奥义点」两道关。
    """
    a = np.asarray(obs34, dtype=np.float32).ravel()
    out = np.zeros(EXT_DIM_SUB_READY, np.float32)
    out[:EXT_DIM] = a[:EXT_DIM]
    live = sub_ready_live(snap, side) if snap else None
    if live is False:
        out[I_SUB_READY] = 0.0
    elif live is True:
        # CD 已确定就绪：只判「正在挨打 + 有奥义点」
        out[I_SUB_READY] = sub_ready(last, now, orbs, hp_s, hp_prev, cd=0.0)
    else:
        out[I_SUB_READY] = sub_ready(last, now, orbs, hp_s, hp_prev)
    return out


def check_ext(obs34):
    """体检 34 维（前 24 位按 24 维规则，后 10 位必须恰好是 0/1）。

    也接受 35 维（末尾多一位 `sub_ready`）—— 两者都合法，因为 34 维是老
    视图、35 维是追加了替身就绪位的新视图（见 `to_sub()`）。
    """
    a = np.asarray(obs34, dtype=np.float32).ravel()
    if a.shape[0] not in (EXT_DIM, EXT_DIM_SUB_READY):
        return False, "维度 %d 既不是 %d 也不是 %d" % (a.shape[0], EXT_DIM, EXT_DIM_SUB_READY)
    ok, why = check(a[:STATE_DIM])
    if not ok:
        return False, why
    tail = a[I_CD_BASE:EXT_DIM]
    if not np.all((tail == 0.0) | (tail == 1.0)):
        return False, "CD 就绪位不是 0/1"
    if a.shape[0] == EXT_DIM_SUB_READY:
        v = float(a[I_SUB_READY])
        if v not in (0.0, 1.0):
            return False, "sub_ready 位不是 0/1"
    return True, "ok"


def describe():
    import nrt_env as E
    lines = ["24 维主契约（nrt_env.STATE_KEYS）："]
    for i, k in enumerate(E.STATE_KEYS):
        mark = " [位置类, NaN=失效]" if i in POS_IDX else ""
        lines.append("  v[%2d] %-14s%s" % (i, k, mark))
    lines.append("")
    lines.append("34 维扩展视图（= 24 维 + 10 个 CD 就绪位，见 cd_ready()）：")
    for i, nm in enumerate(CD_SKILLS):
        lines.append("  v[%2d] cd_ready.%-8s" % (I_CD_BASE + i, nm))
    lines.append("  实测收益：MI 0.346 → 1.518 bit；留出 acc 0.254 → 0.504")
    lines.append("32 维兼容视图：由 to_num32() 投影，仅用于 models/bc22.onnx")
    return "\n".join(lines)


if __name__ == "__main__":
    print(describe())
