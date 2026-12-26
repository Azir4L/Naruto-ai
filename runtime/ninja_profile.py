# -*- coding: utf-8 -*-
"""ninja_profile.py —— 按忍者切换的表（CD / 射程 / DPS / 动作索引 / 连按次数）

为什么需要这一层：`autoplay.py` 里的 `COOLDOWN`、`DEFAULT_RANGE`、`DPS`、
`NAME_IDX`、`PRIORITY`、`COMBO_N` 全是**侠隐佐助**的数值。换忍者后它们不只是
「数值不同」，而是**动作索引指向的技能整个换了**：

    佐助  9 普攻   10 一技能   11 二技能   12 三技能   13 替身 14 备 15 通灵 16 密卷
    佩恩  9 普攻   10 **奥义**  11 **二技能·轮回六道**  12 **一技能·六道之力**
                   13 替身   14（空）  15 通灵  16 密卷

佩恩的轮盘布局（Hough 圆 + adb tap + action_mem 的 aid 交叉验证，见
`models/pain_keys.json`）把奥义放在佐助一技能的位置，一技能放在佐助三技能的
位置。`act1 <idx>` 的索引本身不变，变的是该索引对应的技能。

数值来源：
  · 佩恩技能 ID / CD —— `技能组代码.h`（10-29 全代码包）
      903930201 轮回六道        CD 5.0
      903930301 六道之力        CD 16.0   （实测遮罩 16.6s，与 16.0 对得上）
      903930401 星爆天穹寂灭斩  奥义，无 CD，闸门是 4 奥义点
      903930501 密卷            CD 15.0
      903930601 通灵            CD 20.0
      903930901 替身            CD 15.0
  · 佩恩射程 —— `models/pain_reach.json` 实测（贴身后 1.08 / 2.63 命中，
      4.0+ 全 miss）；轮回六道只在 1.08 命中过一次（它是切道键，不靠伤害）。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")

# ══════════════════════════════════════════════════════════════════════
# 侠隐佐助 90464（历史默认，保持原值不动）
# ══════════════════════════════════════════════════════════════════════
SASUKE = {
    "key": "sasuke",
    "name": "宇佐佐助[侠隐江湖]",
    "res_id": 90464,
    "attack_combo": 16,
    "idx": {"attack": 9, "skill1": 10, "skill2": 11, "skill3": 12,
            "sub": 13, "extra": 14, "summon": 15, "scroll": 16,
            "c1a": 17, "c1c2": 18, "c2a": 19, "c3c2": 20, "c3a": 21,
            "ult_a": 22, "ult_b": 23, "ult_c": 24, "c1La": 25, "c3La": 26},
    "cd": {"skill1": 12.0, "skill2": 12.0, "skill3": 8.0,
           "c1a": 12.0, "c1c2": 12.0, "c2a": 10.0, "c3c2": 8.0, "c3a": 8.0,
           "scroll": 25.0, "summon": 20.0, "sub": 15.0, "attack": 3.40,
           "ult_a": 6.0, "ult_b": 8.0, "ult_c": 5.0, "c1La": 12.0, "c3La": 8.0},
    "range": {"skill1": 1.80, "skill2": 3.84, "skill3": 0.90,
              "attack": 0.00, "c1a": 2.99, "c1c2": 1.04, "c2a": 0.90,
              "c3c2": 3.85, "c3a": 3.85, "scroll": 3.20, "summon": 1.80,
              "ult_a": 1.70, "ult_b": 1.60, "ult_c": 0.70,
              "c1La": 1.55, "c3La": 1.10},
    "dash": {"skill1": 4.82, "skill3": 3.24, "extra": 4.82,
             "c3c2": 3.48, "c3a": 3.65, "attack": 0.46},
    "dps": {"attack": 0.0300, "scroll": 0.0222, "summon": 0.0037,
            "c3a": 0.0112, "skill3": 0.0047, "c1c2": 0.0037, "c1a": 0.0033,
            "skill2": 0.0022, "skill1": 0.0022, "c2a": 0.0034,
            "c3c2": 0.0004, "ult_a": 0.0119, "ult_b": 0.0021, "ult_c": 0.0073,
            "c1La": 0.0095, "c3La": 0.0151},
    "priority": ["c3c2", "c1a", "skill1", "c3a", "skill2", "c1c2", "c2a",
                 "skill3", "scroll", "summon", "attack",
                 "ult_a", "ult_b", "ult_c", "c1La", "c3La"],
    "hold": {"ult_a": 22, "ult_b": 23, "ult_c": 24, "c1La": 25, "c3La": 26},
    "hold_ticks": {"attack": 1, "skill1": 8, "skill2": 10, "skill3": 3,
                   "c1a": 4, "c2a": 4, "c1c2": 8, "c3a": 8, "c3c2": 10,
                   "scroll": 4, "summon": 6,
                   "ult_a": 16, "ult_b": 16, "ult_c": 16,
                   "c1La": 16, "c3La": 16},
}

# ══════════════════════════════════════════════════════════════════════
# 佩恩·六道[漂泊浪客] 90393
# ══════════════════════════════════════════════════════════════════════
# 与佐助的结构差异（决定这张表长什么样）：
#
#   ① **没有独立的三技能**。佩恩的第三个战斗键位置被「奥义」占着（act1 10），
#      一技能在 act1 12、二技能在 act1 11。所以 `skill3` 这个名字在佩恩身上
#      是空槽 —— 不放进 priority，`idx` 里也不给映射，任何 `NAME_IDX["skill3"]`
#      的调用会 KeyError，这比静默发错键安全。
#
#   ② **奥义不走长按派生**。`nrt_actions.HOLD_SPEC` 那五组（22..26）是
#      佐助的「短按技能 + 长按另一个键」组合；佩恩的奥义是**单键直发**
#      （act1 10 → aid 38）。所以 `hold` 为空，`ult` 直接进 `idx`。
#
#   ③ **连招索引 17..21 全部无效**（实测 `act1 17..21` 在佩恩身上不产生任何
#      动作记录、0 伤害）。佩恩的连段来自普攻派生（打完一套按住普攻切道），
#      不是「技能 + 普攻」的双键组合。所以 priority 里不含 c* 系列。
#
#   ④ **节奏核心是切道而不是放技能**：二技能（轮回六道）CD 只有 5 秒，
#      每切一次道，主控道获得辅助道的被动（天道=感知位置 / 人间道=读对手 CD /
#      修罗道=增攻）或子技能（畜/鬼/狄）。所以 priority 把 skill2 排第一。
PAIN = {
    "key": "pain",
    "name": "佩恩·六道[漂泊浪客]",
    "res_id": 90393,
    "attack_combo": 4,          # 天道 4A / 畜生道 3A / 地狱道 2A，取最长
    # ★ 为什么奥义叫 "ult_a" 而不是 "ult"：`autoplay.py` 里十几处硬编码
    #   `("ult_a","ult_b","ult_c")` 的元组判 facing / 硬直 / 奥义点闸门。
    #   把佩恩的奥义注册成 ult_a 就能复用全部既有逻辑，零改动风险。
    #   佩恩只有一个奥义，ult_b / ult_c 不注册（NAME_IDX 里没有 → 不会被选中）。
    "idx": {"attack": 9, "ult_a": 10, "skill2": 11, "skill1": 12,
            "sub": 13, "summon": 15, "scroll": 16},
    "cd": {"skill1": 16.0,      # [官方] 903930301 六道之力；[测] 遮罩 16.6s
           "skill2": 5.0,       # [官方] 903930201 轮回六道（切道闸门）
           "ult_a": 6.0,        # 奥义无 CD，闸门是 4 奥义点；6.0 只是后摇退避
           "scroll": 15.0,      # [官方] 903930501
           "summon": 20.0,      # [官方] 903930601
           "sub": 15.0,         # [官方] 903930901
           "attack": 1.60},     # 4 连 × 0.20 gap + 收招余量（非游戏 CD）
    "min_orbs": {"ult_a": 4},   # 佩恩奥义扣 4 点（ULT_MIN_ORBS 里没有 idx 10）
    "range": {"skill1": 3.20,   # [测] 1.08 / 2.63 命中，4.0 起 miss
              "skill2": 1.60,   # 切道键，伤害次要
              "ult_a": 2.20,    # [测] 贴身命中，远距离未测到
              "scroll": 3.20,   # 沿用佐助实测（秘卷通用）
              "summon": 1.80,   # 沿用佐助实测（通灵通用）
              # ★ 2026-11-10：原来写 0.00（照抄佐助「单点」口径），于是
              #   reach_of(attack) = 0.00 + dash 0.46 = 0.46，而佩恩实战
              #   距离常落在 0.5~1.5 → attack 永远进不了候选，2604 步里
              #   attack 出现 0 次、出招率只有 1.5%。佩恩 4A 是刀剑横扫，
              #   不是佐助的单点拳，按实测首段命中距离取 1.10。
              "attack": 1.10},
    "dash": {"skill1": 2.40,    # 六道之力各道分支多为突进（人间道吸魂是前冲抓取）
             "attack": 0.46},
    "dps": {"skill2": 0.0120,   # 5s CD 且带来被动/子技能 → 单位时间最高
            "skill1": 0.0090,
            "attack": 0.0300,   # 连按主输出来源（沿用佐助口径，待重测）
            "ult_a": 0.0120,
            "scroll": 0.0222,
            "summon": 0.0037},
    # 二技能（切道，5s）排第一：佩恩的收益来自「切道拿被动/子技能」而非放技能。
    "priority": ["skill2", "skill1", "scroll", "summon", "attack", "ult_a"],
    "hold": {},
    "hold_ticks": {"attack": 1, "skill2": 6, "skill1": 12, "ult_a": 16,
                   "scroll": 4, "summon": 6},
    # ★ 贴身后退阈值 = 0：佐助的 0.45 是为了避免「起手被身体挤掉」，
    #   但佩恩 4A 是刀剑横扫、二技能 1.60 射程，贴脸正是输出窗口。
    #   实测 painr3（600 步）里 dist=0.0 占 160 拍（26.7%），这 160 拍
    #   全在 move_X / stick_reset 打转，一招没放。
    "near_exit": 0.0,
}


PROFILES = {"sasuke": SASUKE, "pain": PAIN}


def get(key=None):
    """取 profile。key=None 时读环境变量 NRT_NINJA，默认 sasuke。"""
    k = (key or os.environ.get("NRT_NINJA") or "sasuke").strip().lower()
    if k not in PROFILES:
        raise KeyError("未知 profile %r，可选 %s" % (k, sorted(PROFILES)))
    return PROFILES[k]


def detect(pid=None):
    """从已落盘的证据判断当前是哪个忍者。判不到返回 None。

    ★ 2026-11-11 修：旧实现「只要 `models/pain_keys.json` 存在就返回 pain」
      是错的 —— 那份文件记录的是**曾经测过佩恩的键位**，与「现在场上是
      哪个忍者」无关。后果实测：我方已换回宇智波佐助、`--ninja` 未指定时
      仍套用佩恩的 NAME_IDX（attack 9 / ult_a 10 / skill2 11 / skill1 12），
      于是每一次「技能一」实际按下的是佩恩奥义位 → 整批数据的动作语义错位。

    新判据只看**显式标记**：
      1. `models/transform.json` 里的 `ninja` 字段（由 `set_ninja()` 或
         上次带 `--ninja` 的采集写入）；
      2. 环境变量 `NRT_NINJA`（由 `get()` 处理，这里不重复）。
    宁可不猜，也不要用错表 —— 猜错的代价是一整批数据作废。
    """
    try:
        c = load_cache_path = os.path.join(MODELS, "transform.json")
        if os.path.exists(load_cache_path):
            import json as _json
            d = _json.load(open(load_cache_path, encoding="utf-8"))
            k = str(d.get("ninja") or "").strip().lower()
            if k in PROFILES:
                return k
    except Exception:
        pass
    return None


def set_ninja(key):
    """把「当前忍者」写进 `models/transform.json`，供后续 `detect()` 读取。

    换忍者后必须先调一次（或在采集命令里显式写 `--ninja <key>`）。
    """
    k = (key or "").strip().lower()
    if k not in PROFILES:
        raise KeyError("未知 profile %r，可选 %s" % (key, sorted(PROFILES)))
    p = os.path.join(MODELS, "transform.json")
    d = {}
    if os.path.exists(p):
        try:
            import json as _json
            d = _json.load(open(p, encoding="utf-8"))
        except Exception:
            d = {}
    d["ninja"] = k
    os.makedirs(MODELS, exist_ok=True)
    import json as _json
    with open(p, "w", encoding="utf-8") as f:
        _json.dump(d, f, ensure_ascii=False, indent=1)
    return k


# ══════════════════════════════════════════════════════════════════════
# 把 profile 灌进 autoplay 的模块级表
# ══════════════════════════════════════════════════════════════════════
# 为什么是「直接改模块全局」而不是给每个函数加参数：
# `autoplay.py` 里 COOLDOWN / DEFAULT_RANGE / PRIORITY / NAME_IDX / DPS /
# DPS_N / HOLD_TICKS / DASH / AIR_GATE 这些表被 20+ 处函数和闭包直接引用，
# 加参数要改几十个签名、还会漏。而进程只跑一个忍者 → 一次性的全局覆盖
# 是正确且最小的改动。**必须在 import 之后、run() 之前调用。**
def apply(key=None, verbose=True):
    """把 profile 落到 autoplay 模块全局。返回实际使用的 profile。

    ★ 只覆盖 profile 里列出的键，**不删除**原表里 profile 没有的键
      （佐助的 c1a/c3c2/... 留在表里也无害：`PRIORITY` 换掉之后
       这些名字根本不会进候选；`NAME_IDX` 保留旧映射也不会被 `PRIORITY`
       遍历到）。这样 `apply("pain")` 之后仍可以用 `apply("sasuke")` 还原。
    """
    p = get(key)
    # ★ 2026-11-10：python autoplay.py 时本模块是 __main__，而
    #   import autoplay 会**再建一份模块实例** —— 改的是副本，
    #   __main__ 里跑的仍是佐助表（实测：打印显示 profile=pain，
    #   落盘 aname 却是 skill3/c1c2）。所以优先取 __main__。
    import sys as _sys
    AP = _sys.modules.get("__main__")
    if not hasattr(AP, "NAME_IDX") or not hasattr(AP, "COOLDOWN"):
        import autoplay as AP

    changed = []

    # 1) 动作索引：整表替换（佩恩没有 skill3 / c* / ult_b / ult_c）
    old_idx = dict(AP.NAME_IDX)
    merged_idx = dict(old_idx) if p["key"] == "sasuke" else {}
    merged_idx.update(p["idx"])
    AP.NAME_IDX = merged_idx
    changed.append(("NAME_IDX", old_idx, merged_idx, "动作索引 → 技能名"))

    # 2) CD 表（dict 就地改键，不能 setattr）
    for k, v in p["cd"].items():
        AP.COOLDOWN[k] = v
    changed.append(("COOLDOWN", None, {k: AP.COOLDOWN[k] for k in p["cd"]}, "真实 CD"))
    # 无尽火力表：佩恩的技能更少，退避按同一量级重给
    if p["key"] != "sasuke":
        inf = {k: (0.70 if v <= 6.0 else 1.20) for k, v in p["cd"].items()
               if k != "attack"}
        inf["attack"] = 3.40
        AP.COOLDOWN_INF = inf
        changed.append(("COOLDOWN_INF", None, inf, "无尽火力退避"))

    # 3) 射程 / 冲刺 / DPS / 优先级
    AP.DEFAULT_RANGE = dict(p["range"])
    AP.DASH = dict(p["dash"])
    AP.PRIORITY = list(p["priority"])
    # ★ 锁住射程：`range_cal.json` 是佐助的扫距结果，佩恩必须跳过它，
    #   否则 `load_ranges()` 会把 skill1 拉回 1.8、把 attack 改回 1.2。
    AP._RANGES_LOCKED = (None if p["key"] == "sasuke" else dict(p["range"]))
    changed.append(("_RANGES_LOCKED", None, AP._RANGES_LOCKED, "射程表锁定"))
    # ★ 关掉 `models/dps_table.json`：它是按佐助动作名统计的期望伤害，
    #   换忍者后同名不同义，套用会算错排序。佩恩只用 profile 里的手写 DPS。
    AP._DT_DISABLED = (p["key"] != "sasuke")
    changed.append(("_DT_DISABLED", None, AP._DT_DISABLED, "按名统计的 DPS 表"))
    if p["key"] != "sasuke":
        # ★ 佩恩的 DPS 全表替换：佐助的 c1a/c3c2 等名字不在 PRIORITY 里，
        #   留在 DPS 表里只会让 `DPS_PRIOR_DEFAULT` 的收缩逻辑产生误导。
        AP.DPS = dict(p["dps"])
        AP.DPS_N = {k: 0 for k in p["dps"]}
        AP.DPS_PRIOR = dict(p["dps"])

    # 4) 硬直拍数
    AP.HOLD_TICKS = dict(p.get("hold_ticks") or {})

    # 5) 连按次数（普攻一轮按几次）
    AP.ATTACK_COMBO = int(p.get("attack_combo") or AP.ATTACK_COMBO)
    global COMBO_N_SEED
    COMBO_N_SEED = int(p.get("attack_combo") or 16)

    # 6) 奥义点闸门：佩恩的 ult_a 是 act1 10，`A.min_orbs(10)` 返 0
    global MIN_ORBS_OVERRIDE
    MIN_ORBS_OVERRIDE = dict(p.get("min_orbs") or {})

    # 7) 贴身后退阈值（0 = 贴身不后退，直接开打）
    if "near_exit" in p:
        AP._NEAR_EXIT = float(p["near_exit"])
        changed.append(("_NEAR_EXIT", None, AP._NEAR_EXIT, "贴身后退阈值"))

    if verbose:
        print("[ninja] profile=%s  %s (res_id %s)"
              % (p["key"], p["name"], p["res_id"]))
        print("[ninja] 覆盖 %d 项：%s"
              % (len(changed), ", ".join(n for n, *_ in changed)))
        print("[ninja] PRIORITY=%s" % (AP.PRIORITY,))
        print("[ninja] CD=%s" % ({k: AP.COOLDOWN[k] for k in p["cd"]},))
    return p


MIN_ORBS_OVERRIDE = {}


def min_orbs(nm):
    """带 profile 覆盖的奥义点闸门。autoplay 通过本函数判，不再直调 A.min_orbs。"""
    if nm in MIN_ORBS_OVERRIDE:
        return MIN_ORBS_OVERRIDE[nm]
    import nrt_actions as A
    idx = None
    try:
        # 同 apply()：python autoplay.py 下要读 __main__ 那份 NAME_IDX
        import sys as _sys
        AP = _sys.modules.get("__main__")
        if not hasattr(AP, "NAME_IDX"):
            import autoplay as AP
        idx = AP.NAME_IDX.get(nm)
    except Exception:
        pass
    if idx is None:
        return 0
    return A.min_orbs(idx)
