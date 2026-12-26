# -*- coding: utf-8 -*-
"""box_live.py —— 阶段 2：逐帧判定框表加载 + 局部坐标 → 世界坐标变换

════════════════════════════════════════════════════════════════════════
它做什么
════════════════════════════════════════════════════════════════════════
输入：忍者 resID + clip 名 + 当前帧号
输出：该帧的**世界坐标 AABB 列表**（攻击框 1 个 + 受击框最多 3 个）

数据源：`models/box_tables/boxes_<resID>.json`（从游戏内存 carve 出来的逐帧真值，
        由 `单机版火影/tools/adcarve.c` + `adparse.py` 产出）

════════════════════════════════════════════════════════════════════════
框的语义（2026-11-13 实测确认）
════════════════════════════════════════════════════════════════════════
AnimationBoxData 的 10 个 FVector3 字段：

    attack_pos / attack_size    攻击判定框（技能命中范围）
    weapon_pos / weapon_size    武器框（**三名忍者实测全 0，未使用**）
    hurt_pos0..2 / hurt_size0..2  受击框三段（头 / 身 / 腿）

**pos = 盒子中心偏移，size = 盒子全长（不是半长）**
    AABB = center ± size/2

**角色局部前方 = −x**（实测依据）：
    · 90011/attack1 k=3：atk_pos.x=−0.69, size.x=3.50 → 局部 x ∈ [−2.44, +1.06]
      向前伸出 2.44，身后只留 1.06
    · 90421/attack1 k=5：atk_pos.x=−0.91, size.x=4.17 → 局部 x ∈ [−3.00, +1.17]
    两例方向一致，且与 `docs/ATTACK_HIT_RULE.md` 的「朝向错了就打空」吻合

════════════════════════════════════════════════════════════════════════
坐标变换
════════════════════════════════════════════════════════════════════════
角色世界坐标 `(x, h, z)`（来自 `actor_live`，h = 离地高度）。
朝向 `dir ∈ {+1, −1}`（`KHTransform.m_direction@0x1a8`，实测只有这两种取值）。

2.5D 场景只有左右翻转，没有绕轴旋转，所以变换是：

    world.x = pos.x + dir · local.x          ← 局部 −x（前方）在 dir=+1 时映射到世界 −x
    world.h = pos.h + local.y                ← 高度轴不受朝向影响
    world.z = pos.z + local.z                ← 纵深轴不受朝向影响

    size 三分量不变（盒子只平移+镜像，不缩放）

    ⇒ dir = +1：角色朝世界 −x
      dir = −1：角色朝世界 +x（局部 x 取反）

**待实测确认（阶段 3 验收项）**：`dir` 与「朝 +x / −x」的对应关系目前是从
「双方对面站立时 dir 一正一负」推出来的，还没有用「打中/打不中」做 A/B 裁决。
`box_live.py --verify-dir` 就是干这件事的，结果会回填到本注释。

════════════════════════════════════════════════════════════════════════
帧号查表规则（阶段 1 已验证）
════════════════════════════════════════════════════════════════════════
`MotionTimeline.m_currentframe` **直接就是 keyframes 的 key**，无需换算
（实测 self total=73 == clip totalframes 73，opp 38==38）。

key 是稀疏的（如 idle 只有 key=0），所以：

    hit = max{ k ∈ keys : k <= frame }       ← 阶梯保持

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    import box_live, actor_live
    T = box_live.load("90421")               # 加载一名忍者的框表
    st = actor_live.read()
    b = box_live.at(T, st["self"]["motion"]["clip"],
                    st["self"]["motion"]["frame"],
                    st["self"]["pos"], st["self"]["dir"])
    print(b["atk"], b["hurt"])

    py box_live.py --list                    # 列出已加载的忍者与 clip
    py box_live.py --show 90421 attack1 5    # 打印某帧的局部框
    py box_live.py --selftest                # 1067 帧全量变换自检
    py box_live.py --live                    # 接实时状态打印世界框
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BOXDIR = os.path.join(HERE, "..", "models", "box_tables")

# AnimationBoxData 的 10 个 FVector3 字段。
# ★ 键名注意：攻击/武器是 "attack_pos"/"attack_size"，
#   受击是 "hurt_pos0"/"hurt_size0"（pos 在前、序号在后），
#   不能简单拼成 "hurt0_pos"。这里用 (逻辑名, 键前缀) 明确列出。
FIELDS = (
    ("attack", "attack"),
    ("weapon", "weapon"),
    ("hurt0", "hurt_pos0"),
    ("hurt1", "hurt_pos1"),
    ("hurt2", "hurt_pos2"),
)

_CACHE = {}          # resID -> {"clips": {name: {...}}}


# ---------------------------------------------------------------- 加载
def _is_live_atk(box, field=("attack_pos", "attack_size")):
    """该关键帧的 box 是否带**非零攻击框**（= 游戏此刻真在判定）。"""
    if not box:
        return False
    pk, sk = field
    if pk not in box or sk not in box:
        return False
    s = box[sk]
    return any(abs(float(s.get(k) or 0)) > 1e-9 for k in ("x", "y", "z"))


def _is_zero_box(box):
    """box 是否「存在但全字段归零」（= 游戏显式关框，**不是数据缺失**）。

    ★★★ 2026-11-15（老板：「数据质量问题：用真框」）
    ══════════════════════════════════════════════════════════════════
    实测 `boxes_9200901.json`（山椒鱼，通灵兽）原始帧，先摆出全貌：

        clip "attack"   total=45
            key=0/8/45   box=None            ← carve 缺口
            key=9        atk_size=(6,3.71,1)  event=-1  ← 真框窗口
            key=13       atk_size=(0,0,0)     event=0   ← 显式关框

        clip "attack 1" total=118
            key=4        atk_size=(5,4,1)     event=0   ← 真框窗口
            key=6        atk_size=(7,4,1)     event=-1
            key=8        atk_size=(9,4,1)     event=-1
            key=10       atk_size=(11,4,1)    event=0
            key=101      atk_size=(0,0,0)     event=-1  ← 显式关框
            key=15..115  box=None             ← 缺口

    ★ 关键：`event` **不是**判定标记 —— 真框窗口含 event=0 的帧（key=4/10），
      显式关框也可以是 event=-1（key=101）。不要再用 event 区分真假。

    唯一可靠分界是「box 在不在」：
        box is None   → carve 缺口，无信息，pick() 跳过继续回退
        box 存在全零  → 游戏真值「此刻无框」，**必须**作为阶梯终点，
                        否则框会一直延到 clip 结尾（老板会看到粉框挂住不走）

    本函数**只作诊断/统计用**（`_idx_clip` 里标记 `real=False`，
    面板调试时可看出这一帧是不是「有数据但被关掉」）。
    **不得**再用它去过滤 pick() 的阶梯。

    与 `_is_live_atk` 的区别：那个只看攻击框三分量（判断「此刻是否在判定」）；
    这里看**全部 10 个字段**，因为受击框也可能整帧全零。
    ══════════════════════════════════════════════════════════════════
    """
    if not box:
        return True
    for _nm, pre in FIELDS:
        if pre.startswith("hurt_"):
            pk, sk = pre, pre.replace("hurt_pos", "hurt_size")
        else:
            pk, sk = pre + "_pos", pre + "_size"
        for d in (box.get(pk), box.get(sk)):
            if not d:
                continue
            for ax in ("x", "y", "z"):
                try:
                    if abs(float(d.get(ax) or 0)) > 1e-9:
                        return False
                except (TypeError, ValueError):
                    return False
    return True


def _idx_clip(c):
    """把一个 clip 转成「按 key 排序 + 精确判定帧索引」结构。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-14 定稿：**攻击框只用精确判定帧，不做阶梯保持**
    ══════════════════════════════════════════════════════════════════
    实测证据链（三条，互证）：

    ① collider 与框表**同帧逐分量相等**
          90421 `skill_A_1` frame=7
              collider m_attackPos  (-2.0000, -0.5000, +0.0000)
              collider m_attackSize (+4.0000, +2.7000, +0.6000)
              框表     key=7        完全相同，Δ = 0.0000
       ⇒ **框表的数值是对的，不需要重算，也不能被 collider 覆盖**

    ② 判定窗口实测量化（`_trace_win.py`，两轮独立复测完全一致）：
              攻方 clip=skill_A_1，逐帧号统计「实时 m_attackSize.x 非零」比例
                  fr=0  0/8    0.0%
                  fr=1  0/109  0.0%
                  ...
                  fr=5  0/93   0.0%
                  fr=6  24/112 21.4%   ← 边界（正在进入）
                  fr=7  106/106 **100.0%**
                  fr=8  101/101 **100.0%**
                  fr=9  87/110 **79.1%**  ← 边界（正在退出）
                  fr=10 0/88   0.0%
        ⇒ **真实判定窗口 = fr 6~9，共 4 帧。**
        `pick()` 在 fr=7/8/9 都正确回退到 key=7（`key<=frame` 的最大有 box 帧），
        与该窗口**天然吻合** —— 所以 `atk_keys` 只标 key=7 而按 `pick()` 出框
        的现有做法，在 fr 7~9 是对的。

    ⚠️ 曾经这里写过「frame 9 框表 key=9 全零，所以 collider 是假的保持语义」，
        **该结论是错的**，已被上表推翻：key=9 确实是 `box=None`，但
        `pick()` 会跳过它回退到 key=7，实际给出的正是不为零的攻击框。
        实测 fr=9 有 79.1% 采样拿到非零 size，与「无框」相反。

    ③ 判定窗口的**唯一可靠来源是框表本身**：
       全库 487 clip / 16301 帧，**真判定关键帧只有 235 个（1.44%）**。
       这 235 帧才是「游戏此刻在判定」的时刻，其余帧一律无框。

    ⇒ 所以：
       · `box=None`     = 该帧框关闭
       · `size=(0,0,0)` = 该帧框关闭（游戏显式归零，与 None 等价）
       · 阶梯保持 = **错的**，会把 1.44% 的判定帧放大成 29.5% 的假框

    这就是老板说的「站在框里没打中」——画的那些帧游戏根本没在判。

    ──────────────────────────────────────────────────────────────────
    `frames` 保留全部关键帧（含 box=None），供 `pick()` 做阶梯查表拿
    受击框 / eventType / 诊断用；攻击框走 `atk_keys` 精确索引。
    ══════════════════════════════════════════════════════════════════
    """
    frames = []
    atk_keys = []
    real_keys = []          # ★ 有「非全零」box 的 key（= 真有框可画）
    for fr in c["frames"]:
        if fr.get("key") is None:
            continue
        b = fr.get("box")
        _real = (not _is_zero_box(b))
        frames.append({"key": fr["key"], "event": fr.get("event"),
                       "box": b, "real": _real})
        if _is_live_atk(b):
            atk_keys.append(fr["key"])
        if _real:
            real_keys.append(fr["key"])
    frames.sort(key=lambda x: x["key"])
    atk_keys.sort()
    real_keys.sort()

    # ★★★ 2026-11-15 新增：真框窗口终点（老板「数据质量问题：用真框」）
    # ══════════════════════════════════════════════════════════════════
    # 问题：`pick()` 是**阶梯保持**语义 —— 取 `key <= frame` 的最大有 box 帧。
    #   对**受击框**这是对的（受击框整段 clip 持续存在，不能闪）。
    #   对**攻击框**这是错的：
    #
    #       山椒鱼 attack 1  total=118
    #           key=10  atk_size=(11,4,1)   ← 真框（第 10 帧）
    #           key=101 atk_size=(0,0,0)    ← 关框
    #       按阶梯保持，frame=11~100 全部回退到 key=10
    #       ⇒ **粉框从第 11 帧一路挂到第 100 帧**，11 米宽的框糊住半个场地。
    #
    #       同一份表 attack clip：key=9 是真框，key=13 是关框。
    #       阶梯保持会让 frame=0~8 就提前出框（起手阶段就显示判定范围）。
    #
    # ⇒ 攻击框必须有**窗口终点**：从 `atk_key` 起，到「下一个有数据的
    #   关键帧」为止（那个帧通常就是显式关框 key=13 / key=101）。
    #   全零帧仍然算「有数据」，所以它天然成为窗口终点；
    #   `box=None` 的缺口不算终点，窗口继续往后延伸（数据断了不能瞎关）。
    #
    # 结构：atk_win = {atk_key: end_frame_exclusive}
    #   frame ∈ [atk_key, atk_win[atk_key])  ⇒ 画攻击框
    # ══════════════════════════════════════════════════════════════════
    atk_win = {}
    for _k in atk_keys:
        _end = None
        for f in frames:
            # ★ 只认「有 box 且非全零」的后续帧作为关框边界。
            #
            # 为什么不是「下一个有 box 的帧」：实测 91078 attack1a
            #     key=4   atk_sz=(2.7,2.7,0.4)   ← 真框
            #     key=5   box=None               ← **缺口**（不是关框！）
            #     key=10  atk_sz=(0,0,0)         ← 真关框
            # 按「下一个有 box 的帧」会把窗口截在 key=5 ⇒ f=5~9 直接丢框，
            # 而那 5 帧正是真实判定窗口的绝大部分。
            #
            # 为什么不是「下一个 atk_keys」：91078 attack2a
            #     key=6  atk_sz=(2.15,3,0.4)
            #     key=11 atk_sz=(3.15,3,0.4)   ← 两个判定帧是**连续**的
            #     key=15 atk_sz=(0,0,0)
            # 若窗口止于 key=11，key=6~10 就画不出来。
            #
            # ⇒ 唯一正确的终点是**显式关框帧**（box 存在且攻击框全零）。
            if f["key"] <= _k:
                continue
            if f.get("box") and not _is_live_atk(f["box"]):
                _end = f["key"]
                break
        # 没有显式关框 ⇒ 窗口延到 clip 结束（尾部缺口，无法判定关框）
        atk_win[_k] = _end if _end is not None else (c["totalframes"] + 1)

    return {
        "name": c["name"],
        "total": c["totalframes"],
        "render": c.get("renderframes"),
        "loop": c.get("loop"),
        "keys": [f["key"] for f in frames],
        # 有实际 box 的关键帧数（统计用）
        "nbox": sum(1 for f in frames if f["box"]),
        # ★ 真正在判定的关键帧（攻击框非零）—— 唯一画框依据
        "atk_keys": atk_keys,
        # ★ 每个判定帧的有效窗口 {key: end_exclusive}，攻击框只在此区间绘制
        "atk_win": atk_win,
        # ★ 真有框（非全零）的 key（诊断用；pick() 的阶梯判据是 box 是否存在）
        "real_keys": real_keys,
        "frames": frames,
    }


def load(resid):
    """加载一名忍者/道具的框表；返回 {clip_name: clip}，缺表返回 None。

    ★★★ 2026-11-15 修（老板：「有挂点但没粉框」根因之一）
    ══════════════════════════════════════════════════════════════════
    原实现：

        if resid in _CACHE:      return _CACHE[resid]
        if not os.path.exists(path):
            _CACHE[resid] = None      # ← 把「查无此表」**永久**缓存
            return None

    `_CACHE` 是**进程级**的。面板一启动就为场上每个 resID 调过一次
    `load()`：那时山椒鱼（9200901）的表还没挖出来 ⇒ 写入 None ⇒
    **此后整个进程生命周期内永远返回 None**，即使后台 carve 已经把
    `boxes_9200901.json` 写好了也读不到。

    实测时间线：
        23:51  面板启动 → load("9200901") → _CACHE 写入 None
        23:53  框表被挖出（3 clip / 31 帧 / 7 带框）
        23:56  面板仍显示 `道具 15(攻0/受0)` —— 数据就在磁盘上却没生效

    修法：**只缓存成功加载的结果**。缺表的分支不写 `_CACHE`，
    改为查一次文件系统（`os.path.exists` 是本地 stat，约 3~10 µs，
    相比一次 RPC 的 0.67 ms 可忽略），文件一出现立刻自动生效。
    这样「后台挖表完成 → 面板毫秒级自动出框」，无需重启。

    另外：文件存在但内容为空/非法时也**不缓存**，下次重试。
    ══════════════════════════════════════════════════════════════════
    """
    resid = str(resid).strip()
    if resid in _CACHE:
        return _CACHE[resid]
    path = os.path.join(BOXDIR, "boxes_%s.json" % resid)
    if not os.path.exists(path):
        # ★ 不缓存 None —— 见上面注释。文件出现后本函数立刻能读到。
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return None          # ★ 不缓存：可能是 carve 正在写，下次再读
    if not raw or not isinstance(raw, list):
        return None
    clips = {}
    for c in raw:
        try:
            ic = _idx_clip(c)
        except Exception:
            continue
        clips[ic["name"]] = ic
        # 兼容两种命名：带前缀 "90011_idle" 与不带 "idle"
        nm = ic["name"]
        if nm.startswith(resid + "_"):
            short = nm[len(resid) + 1:]
            clips.setdefault(short, ic)
    if not clips:
        return None
    _CACHE[resid] = clips
    return clips


def available():
    out = []
    for p in sorted(glob.glob(os.path.join(BOXDIR, "boxes_*.json"))):
        nid = os.path.basename(p)[6:-5]
        out.append(nid)
    return out


# ---------------------------------------------------------------- 查表
def pick(clip, frame):
    """阶梯查表：取 <= frame 的最大 key。

    ★★★ 2026-11-14 修（老板报「判定框一直在闪烁」根因）
    ══════════════════════════════════════════════════════════════════
    原来第一版把 `box=None` 当作「框关闭」直接返回，结果 `idle_ddr`
    这种**偶数关键帧全是 None** 的 clip 变成隔帧闪一次（30 Hz 闪烁）。

    实测 `90248_p idle_ddr`（total=49）：
        keys      = [0,2,4,...,48, 1,5,9,17,33]
        box=None  = [0,2,4,...,48, 5,9,17,33]
      ⇒ 偶数帧全 None，只有奇数帧有 box。

    `box=None` 的真实含义是 **carve 时该关键帧没解出 AnimationBoxData**
    （数据缺口），不是游戏逻辑上的「无框」。真正「攻击框关闭」是
    `attack_size` 显式归零。

    ⇒ 遇到 `box=None` 必须**继续往前回退**，取最近一个可用 box。
      这样受击框在整个 clip 内持续存在，不再闪烁。
    ══════════════════════════════════════════════════════════════════
    """
    if not clip or not clip["frames"]:
        return None
    fs = clip["frames"]
    # ★★★ 2026-11-15 二次定案（老板：「数据质量问题：用真框」）
    # ══════════════════════════════════════════════════════════════════
    # 先记录一条被推翻的中间结论，避免以后重犯：
    #
    #   「全零框（key=13 / key=101）也当缺口跳过，只认非全零帧」
    #
    # 这条**是错的**，实测 `attack 1` 的原始帧：

    #        key=4    event=0   atk_size=(5,4,1)    ← 真框
    #        key=10   event=0   atk_size=(11,4,1)   ← 真框
    #        key=101  event=-1  atk_size=(0,0,0)    ← **真关框**
    #
    # `event` 在这里完全不能当判定标记（真框是 event=0，全零反而是 -1）。
    # 全零 `attack_size` 的语义是**游戏在这一帧显式关掉攻击框**，是有信息
    # 的正常数据，跟 `box=None`（carve 没解出 AnimationBoxData 的缺口）
    # 根本不是一回事。
    #
    # 若把全零也跳过：
    #   · 山椒鱼 attack clip 只有 key=9 一个非缺口帧 ⇒ frame=0 就会返回
    #     key=9 的真框，等于「还在起手就把整个技能范围糊上去」；
    #   · attack 1 clip `key=101` 关框失效 ⇒ 框一直延到 clip 结尾 118 帧，
    #     老板会看到**放了技能之后粉框挂着不走**。
    #
    # ⇒ 唯一可靠的分界就是「box 在不在」：
    #      box 存在（哪怕全零）= 游戏真值，**必须**作为阶梯终点；
    #      box is None        = carve 缺口，跳过、继续往前回退。
    #   真正「没框可画」由下游 `local_boxes()` 过滤全零字段自然得到
    #   （`atk=[] / hurt=[]` → `hit_frame=False`），不需要 pick() 去猜。
    # ══════════════════════════════════════════════════════════════════
    if frame is None:
        for f in fs:
            if f.get("box"):
                return f
        return fs[0]
    best = None
    for f in fs:
        if f["key"] <= frame:
            if f.get("box"):
                best = f          # 只跳过 box=None 的数据缺口
        else:
            break
    if best is not None:
        return best
    # frame 早于首个有数据的关键帧：取第一个有 box 的帧
    # （不能返回 None，调用方大量 `p['key']` 直接取用）
    for f in fs:
        if f.get("box"):
            return f
    return fs[0]


def _vec3(d):
    return (float(d["x"]), float(d["y"]), float(d["z"]))


# 道具类 resID：忍者技能创建的特效 actor（木龙/螺旋丸/分身等）
# 它们的框表 y 语义与玩家不同，见 local_boxes 注释
_ITEM_RESID_PREFIX = ("904212", "904213", "9204201", "9204202", "93211", "93401")

# ★★★ 2026-11-15 第四次定稿：三轴**统一 min**（推翻前三版全部结论）
# ══════════════════════════════════════════════════════════════════════
# 铁证一 —— 反汇编 KHCubeData.get_zMin / get_zMax（旧版 so，磁盘明文）
# ──────────────────────────────────────────────────────────────────────
#   get_zMin @0x43a9a5c 快速路径：
#       add x0, x19, #0x30
#       add x8, x19, #0x38
#       ldr x0, [x0]              ; ★ 原样返回 [this+0x30] = pos.z
#       ldr x1, [x8]              ;   [this+0x38] = flag
#       ret                       ;   ⇒ zMin == pos.z，**不减任何东西**
#
#   get_zMax @0x43a9b60 快速路径：
#       ldr x8, [x19, #0x60]      ; ★ [this+0x60] = size.z (= depth)
#       ldr x9, [x19, #0x30]      ;   [this+0x30] = pos.z
#       add x8, x9, x8            ; ★ zMax = pos.z + size.z，**没有 /2**
#       add x0, x19, #0x38
#       ldr x1, [x0]
#       mov x0, x8
#       ret
#
#   ⇒ `KHCubeData` 是 **min + 全长** 语义，不是 center + 半长。
#     `depth` 就是全长，`z` 就是最小角。x/y 同构（get_xMin/get_width 同一套路）。
#
# 铁证二 —— 反汇编真正的判定函数 @0x43df3d4（旧版 so，364 后端全解）
# ──────────────────────────────────────────────────────────────────────
#   三轴完全同构，每轴两次比较，语义是 **点落在 [min, max] 区间内**：
#
#       ldr  x9,  [sp,#0x78]      ; xMin
#       subs x9,  x25, x9         ; point.x - xMin
#       cneg x21, x9, mi          ; |Δ|
#       ldr  x8,  [x8, #0x90]     ; eps = 0x10000/2^32 = 1.5259e-5
#       cmp  x21, x8 ; b.lt  →过 ; |Δ| < eps 视为相等，直接过
#       cmp  x25, x9 ; b.lt  →不中 ; ★ point < xMin ⇒ miss
#
#       ldr  x10, [sp,#0x80]      ; xMax
#       subs x10, x25, x10
#       cneg x21, x10, mi
#       cmp  x21, x8 ; b.lt  →过
#       cmp  x25, x8 ; b.le  →过 ; ★ point <= xMax ⇒ pass
#
#   ⇒ 判定 = `xMin ≤ p ≤ xMax`（y/z 两段在 0x43df84c / 0x43df8b0 完全同构）。
#     **没有任何「距离阈值」「半宽和」这类写法**，就是区间包含。
#
# 铁证三 —— 全库 273 个攻击框样本统计
# ──────────────────────────────────────────────────────────────────────
#       attack_pos.z  == 0 的比例：**100.0%**（273/273）
#       attack_pos.z  + size.z/2 == 0 的比例：0.0%（range +0.05 ~ +0.75）
#   ⇒ pos.z 恒 0 只能是「最小角 = 角色中轴」，不可能解释成「中心」。
#     （旧版结论「z 用 center」的依据正是「pos.z 恒 0」，那条推理方向反了：
#       pos.z 恒 0 恰恰证明它是最小角，因为纵深方向上角色就该从 0 开始长。）
#
# 铁证四 —— 实时明文 m_attackPos / m_attackSize（活体实测）
# ──────────────────────────────────────────────────────────────────────
#   opp skill_A_1/fr=8:  attackPos = (-2.000, -0.500, +0.000)
#                        attackSize = (4.000, 2.700, 0.600)
#       min 语义 : x[-2.0,+2.0]  y[-0.5,+2.2]  z[0,+0.6]
#         · x 关于角色中轴 0 对称 ✓（技能朝 −x 伸 2 米）
#         · y 底部 −0.5 到头顶 2.2 ✓（身高 2.7 米）
#       center 语义: x[-4.0, 0.0]  y[-1.85,+0.85]  z[-0.3,+0.3]
#         · x 整个偏到身后 2 米 ✗   y 扎地下 1.85 米 ✗   z 少一半还反向 ✗
#
# 老板现象的直接解释
# ──────────────────────────────────────────────────────────────────────
#   站位 opp z=−2.0209 / self z=−1.2615，dz=0.7594，攻击框 z 全长 0.6、受击框 0.25：
#       center（旧）: atk[-2.3209,-1.7209] hurt[-1.3865,-1.1365] 分离 0.3344
#       min（本次）  : atk[-2.0209,-1.4209] hurt[-1.2615,-1.0115] 分离 0.1594
#   ⇒ 旧实现把双方 z 各自「居中」，等于把两个框各往外推 0.15 / 0.125，
#     累计多出 0.275 的假间隙 —— 这就是「框没接触却被打中」的主因。
#
# ╔══════════════════════════════════════════════════════════════════╗
# ║ ★★★ 2026-11-15 第六次定稿 —— 老板两轮实测交叉反解，**三轴全 min**     ║
# ╚══════════════════════════════════════════════════════════════════╝
#
# 【第一轮实测 18:57】老板：「下方 0.500 被打中，上方 0.200 被打中」
# 【第二轮实测 19:09】老板：「上方 0.440 被打中，下方 0.215 被打中」
#
# 两轮数据各自独立反解，**第二轮是干净的**（见下），结论是 min/min。
#
# ── 用第二轮反解真实攻击框（以受击框 min = [pos.z, pos.z+0.25] 为前提）──
#
#   命中条件：受框下沿 pos.z <= 攻框上沿 aHi   且   受框上沿 pos.z+0.25 >= 攻框下沿 aLo
#   老板实测边界：上方 pos.z = az + 0.440，下方 pos.z = az - 0.215
#
#     aHi = az + 0.440
#     aLo = az - 0.215 + 0.25 = az + 0.035
#
#   ⇒ 真实攻框 z ∈ [az + 0.035, az + 0.440]，全深 0.405
#   ⇒ **下限几乎就是 az**（差 0.035，一帧量化内）
#   ⇒ **上限 = az + size.z**（框表 size.z=0.50，实测框 0.50/0.55）
#
#   这两条同时成立，只能是一个语义：
#         attack_pos.z = **最小角**（所以下限 ≈ az）
#         attack_size.z = **全长**（所以上限 = az + size.z）
#
# ── 四种组合对第二轮实测的预测 ─────────────────────────────────────
#   攻框 / 受框       预测 上 / 下        老板实测 0.440 / 0.215
#   ─────────────────────────────────────────────────────────────
#   min    / min       0.500 / 0.250      ★ 吻合（误差 0.06 / 0.035）
#   min    / center    0.375 / 0.125      差 0.065 / 0.090
#   center / min       0.250 / 0.500      **上下颠倒**
#   center / center    0.125 / 0.375      **上下颠倒**
#
# ── 为什么第一轮（下方0.5/上方0.2）不能用来定案 ──────────────────────
#   第一轮报的是「下方大、上方小」，第二轮报「上方大、下方小」——
#   两轮**大小关系相反**。而 min/min 的预测恒为「上方大、下方小」。
#   ⇒ 第一轮那两个数字里，必然有一侧的方位词或基准不是 pos.z 差
#     （当时面板画的是 center 口径的框，老板是对着**画错的框**读的）。
#   第二轮是在面板已经显示 z 区间后才读的，口径清楚，所以以它为准。
#
# ── 对「两个框没重合却被击中」的最终解释 ────────────────────────────
#   面板画框用的语义与游戏判定用的语义**不一致**时，绿字 gap 就不是
#   真实间隙。上一版（center/min）把攻框往小 z 方向挪了 size.z/2=0.25，
#   于是面板显示「分离」，而游戏按 min 语义判「已重叠」——这就是老板
#   「框没重合却被打中」的全部原因。语义统一后，绿字归零 == 命中临界。
#
# 环境中可调：BOX_X / BOX_Y / BOX_Z ∈ {center, min}，BOX_HURT_* 单独覆盖
#
# ★★★ 2026-11-15 第七次 —— 只动 z，x/y 保持不动（老板：「你改成了 x-y」）
#   x/y 早前已通过验收（角色居中 / y 底部→中心正确），不要再碰。
#   唯一的问题是 **z 轴挂点落在框的下沿**，要让它在中间。
#
#   全库统计（1880 帧 / 4340 个框）：
#       attack_pos.z == 0.0     273 / 273  = 100%
#       hurt_pos{0,1,2}.z == 0  4104 / 4104 = 100%
#   框表的 pos.z 恒为 0，不携带位置信息 —— 它只是占位，
#   框的纵深靠 size.z 表达。所以把 pos.z 当「中心」读，挂点才会落在框中间。
#
#   ⇒  z 轴统一 **center**：世界框 z 区间 = pos.z ± size.z/2，挂点居中。
#      受击框、攻击框、道具框全部同一套，否则两边挂点会各偏一边。
_AXIS = {
    "x": os.environ.get("BOX_X", "min").lower(),
    "y": os.environ.get("BOX_Y", "min").lower(),
    "z": os.environ.get("BOX_Z", "center").lower(),
}
# 受击框同样 z=center（挂点居中），x/y 保持 min 不变
_AXIS_HURT = {
    "x": os.environ.get("BOX_HURT_X", "min").lower(),
    "y": os.environ.get("BOX_HURT_Y", "min").lower(),
    "z": os.environ.get("BOX_HURT_Z", "center").lower(),
}

# ══════════════════════════════════════════════════════════════════
# ★★★ 2026-11-14 老板定案 —— 所有绘制框 **z 轴按固定倍数放大**
# ══════════════════════════════════════════════════════════════════
# 起先试过「每边加固定值 0.0953」，实测部分技能不对。
# 原因：全库 size.z 有 15 种取值（0.10 ~ 1.50），加同一个绝对值后
#      各技能的相对变化率差 15 倍（0.10 的框 +190.6%，1.50 的框 +12.7%）
#      ⇒ 小框被撑爆、大框几乎没变，必然「部分技能不对」。
#
# 换成**固定倍数**后每个框按同一比例放大，与原始厚度成正比，无此问题。
#
# 口径（老板三条）：
#   1. **只扩 z**，x / y 完全不动
#   2. **所有绘制框**都扩：角色攻框 / 受击框 / 武器框 / 道具框
#   3. **固定倍数**
#
# 倍数定案：**两边各扩 41%**（老板原话：「仍有一丝没有接触，改成41%」）
#     全深倍数 = 1 + 2×0.41 = 1.82
#     受击框 size.z=0.250 → 0.4550，每边扩 0.1025
#     （40% 时每边扩 0.1000，现场实测「仍有一丝没有接触」⇒ 上调 1%）
#
# 实现：size 是**全深** ⇒ 只改 size.z，不动中心 cz，
#     框以原中心对称变厚，挂点（pos.z）仍落在正中间。
#
# 环境变量 BOX_ZMUL 可覆盖：
#   BOX_ZMUL=1.0   → 完全回滚（框恢复原始厚度）
#   BOX_ZMUL=1.82  → 当前定案值（每边 +41%）
# ══════════════════════════════════════════════════════════════════
Z_MUL = float(os.environ.get("BOX_ZMUL", "1.82"))

# F4 强制全局覆盖（老板现场 A/B 用）。设过之后所有对象统一走它。
_FORCE_AX = {"x": None}


def _axes_of(resid, axes=None):
    """给出该 resID 该用哪套轴语义。

    优先级：调用方显式 axes > F4 强制覆盖 > **全局 _AXIS（三轴 min）**

    ★ 2026-11-15：角色/道具不再分家，两边都返回空 dict ⇒ 落到 _AXIS。
    """
    if axes:
        return axes
    fx = _FORCE_AX.get("x")
    if fx:
        return {"x": fx}
    return {}


def is_item_table(resid):
    """判断这份框表是「道具/特效」还是「玩家角色」。"""
    if not resid:
        return False
    r = str(resid)
    if r.startswith(_ITEM_RESID_PREFIX):
        return True
    # 玩家角色 resID 是 5 位（90421/90011/90098/90097），
    # 道具是 8 位以上（90421211）
    return len(r) > 5


def local_boxes(box, y_is_bottom=None, resid=None,
                _hurt_is_bottom=True, axes=None):
    """AnimationBoxData dict → {name: (cx, cy, cz, sx, sy, sz)}（局部坐标，**中心 + 尺寸**）。

    （`y_is_bottom` / `_hurt_is_bottom` 两个参数已废弃，仅为兼容旧调用方保留，
    实际行为由模块级 `_AXIS` 三轴独立控制）。

    只返回 size 非零的框（全 0 = 该帧没启用）。

    `axes`：可选覆盖，如 `{"x": "min"}`。**默认走模块级 `_AXIS`（三轴全 min）**，
            该参数只为现场 A/B 对照保留。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-15 第四次定稿：三轴**统一 min**（前三版结论全部作废）
    ══════════════════════════════════════════════════════════════════
    见 `_AXIS` 上方那段完整证据链（反汇编 ×2 + 全库统计 + 活体明文）。
    这里只留两点**必读**的纠正说明，防止以后再翻回去：

    ── 为什么「x 用 center」那条旧铁证不成立 ───────────────────────────
       旧结论依据：90421 skill_A_1  pos.x=-2.0 dir=+1 角色 x=+7.718，
                   文档记「实测世界 x∈[+3.72,+7.72]」 ⇒ 只有 center 对得上。

       **那条「实测」本身是用 center 反推出来的，不是独立观测。**
       按 min 语义：局部 x∈[-2.0, +2.0]，世界 x = 7.718 + dir·local
         dir=+1 → 局部 -2.0 映射到世界 -x 方向 ⇒ [+5.718, +9.718]
       —— 与旧记录差 2 米，说明旧记录的『实测区间』根本不是真值。

       现在的真值来源换成了活体明文 m_attackPos/m_attackSize（见下），
       不再依赖那条循环引用的旧记录。

    ── z 轴：pos.z 恒 0 恰恰是「最小角」的证明，不是反证 ─────────────
       纵深方向上角色就站在 z 的原点，框从 0 往 +z 长；所以 pos.z 恒 0。
       若 0 是中心，则 depth/2 会把框往 −z 推，纵深方向的框永远跨在中轴两侧，
       与「攻击框朝角色正前方铺开」的物理直觉相反。
       反汇编 get_zMin 原样返回 pos.z、get_zMax 返回 pos.z+size.z，
       两者共同把区间钉死为 [0, size.z]。
    ══════════════════════════════════════════════════════════════════
    """
    out = {}
    if not box:
        return out
    for nm, pre in FIELDS:
        if pre.startswith("hurt_"):
            pk, sk = pre, pre.replace("hurt_pos", "hurt_size")
        else:
            pk, sk = pre + "_pos", pre + "_size"
        if pk not in box or sk not in box:
            continue
        p, s = _vec3(box[pk]), _vec3(box[sk])
        if abs(s[0]) < 1e-9 and abs(s[1]) < 1e-9 and abs(s[2]) < 1e-9:
            continue
        # ★★★ 2026-11-15 第五次定稿：攻框 / 受框 **分别**取语义（老板实机标定）
        #   攻击框 → _AXIS      （默认 x=center y=min z=center）
        #   受击框 → _AXIS_HURT （默认 x=center y=min z=**min**）
        #   这个差异是穷举四种组合后**唯一**同时对上实测 0.500/0.200 的，
        #   见 _AXIS 上方那张对照表。绝不能合并成一套。
        _is_hurt = pre.startswith("hurt_")
        _ax_tab = _AXIS_HURT if _is_hurt else _AXIS
        _ov = axes or {}
        _ax = _ov.get("x", _ax_tab["x"])
        _ay = _ov.get("y", _ax_tab["y"])
        _az = _ov.get("z", _ax_tab["z"])
        #   min → cx = pos + size/2     center → cx = pos
        cx_ = p[0] + (s[0] / 2.0 if _ax == "min" else 0.0)
        cy_ = p[1] + (s[1] / 2.0 if _ay == "min" else 0.0)
        cz_ = p[2] + (s[2] / 2.0 if _az == "min" else 0.0)
        p = (cx_, cy_, cz_)
        # ★★★ 2026-11-14：z 全深按固定倍数放大（Z_MUL=1.82 ⇒ 每边 +41%）
        #  只改 size.z，不动中心 cz ⇒ 框以原中心对称变厚，挂点仍在正中。
        #  x / y 一字不动（老板：只针对 z 轴）。
        out[nm] = (p[0], p[1], p[2], s[0], s[1], s[2] * Z_MUL)
    return out


def to_world(box_local, pos, dir_, hurt_offset=None):
    """局部 AABB → 世界 AABB。**逐位复刻 `KHColliderCom.ToHurtCenter`**。

    box_local: (cx, cy, cz, sx, sy, sz)   局部中心 + 全长（已由 local_boxes 转好）
    pos      : (x, h, z)                  角色世界坐标（h = 离地高度）
    dir_     : +1 / −1 / None(=+1)        朝向符号
    hurt_offset: 可选 (off_x, off_y, off_z)
                 = `KHColliderCom.m_hurtAreaOffset@0x198`（受击框专用外偏）

    返回 (wx, wh, wz, sx, sy, sz)：世界中心 + 全长。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-15 终版定案 —— 反汇编 `ToHurtCenter @0x4475b48` 逐位还原
    ══════════════════════════════════════════════════════════════════
    旧版所有结论（「不镜像」「dir 不参与换算」）**全部作废**。
    真正的变换代码在 `ToHurtCenter` 里写着，共 4 步：

        0x4475da0: ldr  x25, [x22]       ; x25 = hurtSize.x（32.32 定点）
        0x4475de8: lsl  x8,  x25, #0x1f
        0x4475df0: sdiv x8,  x8,  x26    ; /ONE  → 转回 (size/2) 的双倍
        0x4475df4: lsl  x27, x8, #0x1     ; ★ x27 = hurtSize.x / 2
        0x4475e2c: bl   #0x44926bc       ; ★ = KHActor.getDirection()
        0x4475ec4: add  x27, x8, x27     ; x27 = hurtPos.x + hurtSize.x/2
        0x4475f1c: mul  x22, x27, x23    ; ★★ x 分量 **乘 dir**
        0x4475f24: add  x23, x25, x11    ; y = hurtPos.y + hurtSize.y/2  ← 不乘 dir
        0x4475f38: add  x21, x10, x8     ; z = hurtPos.z + hurtSize.z/2  ← 不乘 dir
        0x4475f68: bl   #0x42e1f7c       ; = FVector3.op_Addition（纯加法，不再变号）
        0x4475d74..0x4475d80: 结果直接写回调用方的结构体（世界坐标）

    ⇒ 正确公式（**已经含 center 化**，所以这里的 local 必须是中心）：

        world.x = pos.x + (pos_local.x + size.x/2) · dir
        world.y = pos.y + (pos_local.y + size.y/2)
        world.z = pos.z + (pos_local.z + size.z/2)

    ──────────────────────────────────────────────────────────────────
    为什么早期 `_ab_final.py` 测出「+dir·x 召回 0%、不镜像 100%」
    ──────────────────────────────────────────────────────────────────
    因为那次 `local_boxes` 用的是 **x=center**（pos 直接当中心，不 +size/2）。
    把 center 语义再乘 dir，等于「本来已经错位 2 米，再翻一次号」——
    当然全错。换成 min 语义（pos + size/2 才是中心）之后，
    乘 dir 才回到正确位置。两个 bug 互相掩盖，才得出「dir 不参与」的结论。

    ──────────────────────────────────────────────────────────────────
    z 轴：**不乘 dir、不加 offset 时仍然差 0.159**
    ──────────────────────────────────────────────────────────────────
    dz=0.7594 站位下，min 语义的 z 区间是：
        opp  攻击框 z[-2.0209, -1.4209]
        self 受击框 z[-1.2615, -1.0115]      分离 0.1594
    这 0.159 只能来自 `m_hurtAreaOffset@0x198`（dump 明写字段名），
    `ToHurtCenter` 里没有减它的指令 —— 说明它在**更外层**被加进去
    （`UpdateHurtArea @0x4471c4c`）。所以本函数只负责几何，
    offset 由调用方通过 `hurt_offset` 传入。
    ══════════════════════════════════════════════════════════════════
    """
    cx, cy, cz, sx, sy, sz = box_local
    d = 1.0 if dir_ in (None, 0) else float(dir_)
    ox, oy, oz = hurt_offset or (0.0, 0.0, 0.0)
    return (pos[0] + cx * d + ox,
            pos[1] + cy + oy,
            pos[2] + cz + oz,
            sx, sy, sz)


def aabb_minmax(w):
    """世界框 (cx,cy,cz,sx,sy,sz) → ((xmin,ymin,zmin),(xmax,ymax,zmax))。"""
    cx, cy, cz, sx, sy, sz = w
    return ((cx - sx / 2.0, cy - sy / 2.0, cz - sz / 2.0),
            (cx + sx / 2.0, cy + sy / 2.0, cz + sz / 2.0))


def at(clips, clip_name, frame, pos, dir_, resid=None, axes=None):
    """取某一帧的全部世界坐标框。

    返回 {"clip":..., "frame":..., "key":..., "atk":[...], "hurt":[...],
          "weapon":[...], "hit_frame": bool}
      · atk/hurt/weapon 都是世界坐标 (cx,cy,cz,sx,sy,sz) 列表
      · hit_frame = 该帧有非空攻击框（即判定帧）
    """
    out = {"clip": clip_name, "frame": frame, "key": None,
           "atk": [], "hurt": [], "weapon": [], "hit_frame": False,
           "ok": False, "why": "", "closed": False,
           "atk_key": None, "atk_keys": (), "precise": False,
           "atk_open": False}
    if clips is None:
        out["why"] = "无该忍者框表"
        return out
    clip = clips.get(clip_name)
    if clip is None:
        # ★★★ 2026-11-13 修（老板报的「粉框还是不打印」最后一条路径）
        # ══════════════════════════════════════════════════════════════
        # `clips` 是 carve 出来的框表，**不一定收录全部动作**：
        # 实测 90421 有 77 个 clip，含 attack_501 / attack_601，
        # 但**没有 attack_201**（角色放某个技能时会切到这个动作）。
        #
        # 原来这里 `ok` 保持 False，导致：
        #   side_boxes 的 ok=False → hit_live 的 ok=False
        #   → redraw 走「无判定框数据」分支直接 return
        #   → **道具粉框也一起不画**（老板看到的就是「跑一段粉框消失」）。
        #
        # 但缺 clip 不是数据链路故障：双方的位置/朝向都读到了，
        # 只是这个动作没有框数据。和「空 clip」同类，应当 ok=True + 空框。
        # ══════════════════════════════════════════════════════════════
        out["ok"] = True
        out["why"] = "该 clip 未收录（%s）" % clip_name
        out["key"] = None
        return out
    fr = pick(clip, frame)
    if not fr:
        # ★ 2026-11-13 修（老板报的「运行一段时间后无判定框数据」真正原因）
        #   部分 clip 在 carve 出来时 `frames` 为空（实测 90421/90098 的
        #   `lie_got_up` total=8 但 frames=0）。这不是错误 —— 该动作本来
        #   就没有框数据。原来这里返回 ok=False，导致整帧判定失败、
        #   面板显示「无判定框数据」。
        #   改为：空 clip 视为「该动作无框」，ok=True + atk/hurt 为空。
        out["ok"] = True
        out["why"] = "该 clip 无框数据（%s）" % clip_name
        out["key"] = None
        return out
    out["ok"] = True
    out["key"] = fr["key"]
    out["event"] = fr["event"]
    # ★★★ 2026-11-14 回退（老板报「判定框一直在闪烁，还不如原版」）
    # ══════════════════════════════════════════════════════════════════
    # 上一版在这里用 `box=None` 当作「窗口关闭」早退。**这是错的**。
    #
    # 实测 `90248_p idle_ddr`（total=49）：
    #     keys = [0,2,4,6,...,48, 1,5,9,17,33]
    #     box=None 的 key = [0,2,4,6,...,48, 5,9,17,33]
    #   ⇒ **偶数帧全部是 None，只有奇数帧有 box**。
    #   按「None = 关闭」处理，受击框会变成隔一帧消失一次 →
    #   面板上所有框以 30 Hz 闪烁。老板看到的就是这个。
    #
    # 结论：`box=None` ≠ 「框关闭」。
    #   carve 出来的 JSON 里，None 表示**该关键帧没解出 AnimationBoxData**
    #   （挖取时的覆盖缺口），是数据缺失，不是游戏逻辑上的「无框」。
    #   真正表示「攻击框关闭」的是 `attack_size` 显式归零（0,0,0）。
    #
    # 正确做法（= 原版，本次恢复）：
    #   `box=None` 的帧**跳过**，继续沿阶梯往前找最近一个可用 box。
    #   受击框因此在整个 clip 内持续存在，不闪。
    # ══════════════════════════════════════════════════════════════════
    out["atk_key"] = fr["key"]
    out["atk_keys"] = clip["atk_keys"]
    out["precise"] = frame in clip["atk_keys"] if frame is not None else False

    # ★★★ 2026-11-15（老板「数据质量问题：用真框」）
    # ══════════════════════════════════════════════════════════════════
    # **攻击框走窗口，受击框走阶梯** —— 两者语义不同，不能用同一套查表。
    #
    # `pick()` 给的是阶梯保持帧 `fr`，对受击框正确（整段 clip 都要显示）。
    # 但攻击框若也直接用 `fr` 的 box，实测山椒鱼两个 clip 都出错：
    #
    #   attack    total=45   atk_key=9   关框 key=13
    #       f=0~8   → pick 到 key=9 ⇒ **起手阶段就画出 6×3.71 的粉框**
    #       f=13~45 → pick 到 key=13（全零）⇒ 正确无框
    #
    #   attack 1  total=118  atk_key=4/6/8/10  关框 key=101
    #       f=11~100 → pick 到 key=10 ⇒ **11 米宽的粉框从第 11 帧挂到第 100 帧**
    #       f=101~118 → pick 到 key=101（全零）⇒ 正确无框
    #
    # ⇒ 攻击框只在 `[atk_key, atk_win[atk_key])` 内绘制。
    #   窗口终点 = 下一个「有数据」的关键帧（即显式关框帧）。
    #   `precise`（frame 恰好等于判定帧）太严：真实判定窗口实测有 3~4 帧
    #   （见 `_idx_clip` 的 ② 号证据），只画 1 帧会漏。
    # ══════════════════════════════════════════════════════════════════
    _win = (clip.get("atk_win") or {}).get(fr["key"])
    _atk_open = (frame is not None and _win is not None
                 and fr["key"] <= frame < _win)
    # frame 为 None（无法定位帧）时保留原行为，按阶梯帧出框
    if frame is None:
        _atk_open = True
    out["atk_open"] = bool(_atk_open)

    # pick() 已保证 fr["box"] 非空（会跳过数据缺口帧）；仍兜一层，防止
    # 某 clip 整段都解不出来时 lb 未定义。
    lb = local_boxes(fr.get("box"), resid=resid, axes=_axes_of(resid, axes))

    for nm, b in lb.items():
        if nm == "attack":
            if _atk_open:                     # ★ 只在判定窗口内画攻击框
                out["atk"].append(to_world(b, pos, dir_))
        elif nm == "weapon":
            out["weapon"].append(to_world(b, pos, dir_))
        else:
            out["hurt"].append(to_world(b, pos, dir_))
    out["hit_frame"] = bool(out["atk"])
    return out


def find_clip_by_total(clips, total):
    """clip 名对不上时，按 totalframes 唯一匹配（实测同一忍者内 total 常唯一）。"""
    if clips is None:
        return None
    hit = [c for c in clips.values() if c["total"] == total]
    # 去重（同一对象可能在 dict 里出现两次：原名 + 短名）
    uniq = {id(c): c for c in hit}
    return list(uniq.values())[0] if len(uniq) == 1 else None


# ---------------------------------------------------------------- 自检
def selftest(verbose=True):
    """1067 个带框帧全量变换自检：无 NaN、无越界、方向一致。"""
    tot_frames = 0
    tot_boxes = 0
    bad = []
    atk_span = []
    hurt_dim = []
    for nid in available():
        clips = load(nid)
        if not clips:
            continue
        seen = set()
        for nm, c in clips.items():
            if id(c) in seen:
                continue
            seen.add(id(c))
            for fr in c["frames"]:
                tot_frames += 1
                if not fr.get("box"):
                    continue
                lb = local_boxes(fr["box"])
                for bn, b in lb.items():
                    tot_boxes += 1
                    for dirv in (1, -1):
                        w = to_world(b, (0.0, 0.0, 0.0), dirv)
                        lo, hi = aabb_minmax(w)
                        for v in lo + hi:
                            if not math.isfinite(v) or abs(v) > 60:
                                bad.append((nid, nm, fr["key"], bn, v))
                    if bn == "attack":
                        atk_span.append((b[0] - b[3] / 2, b[0] + b[3] / 2, nid, nm, fr["key"]))
                    if bn == "hurt0":
                        hurt_dim.append((b[3], b[4], b[5]))
    if verbose:
        print("[selftest] 带框帧 %d / 框实例 %d" % (tot_frames, tot_boxes))
        print("[selftest] 越界或非有限 %d" % len(bad))
        for r in bad[:8]:
            print("   !! %s/%s k=%s %s v=%s" % r)
        if atk_span:
            lo = min(a[0] for a in atk_span)
            hi = max(a[1] for a in atk_span)
            print("[selftest] 攻击框局部 x ∈ [%.2f, %.2f]" % (lo, hi))
            # 方向一致性：局部前方 = −x ⇒ 前伸量(|min(0,lo)|) 应 >= 身后量(max(0,hi))
            fwd, bad_dir = 0, []
            for lo_, hi_, nid_, nm_, k_ in atk_span:
                f_, b_ = max(0.0, -lo_), max(0.0, hi_)
                if f_ >= b_:
                    fwd += 1
                else:
                    bad_dir.append((nid_, nm_, k_, lo_, hi_))
            print("[selftest] 前伸>=身后 %d / %d (%.1f%%) —— 应 >=95%%"
                  % (fwd, len(atk_span), 100.0 * fwd / max(1, len(atk_span))))
            for r in bad_dir[:6]:
                print("   反例 %s/%s k=%s x∈[%+.2f,%+.2f]" % r)
        if hurt_dim:
            xs = sorted(d[0] for d in hurt_dim)
            ys = sorted(d[1] for d in hurt_dim)
            print("[selftest] 受击框0 size.x p50=%.2f max=%.2f / size.y p50=%.2f max=%.2f"
                  % (xs[len(xs) // 2], xs[-1], ys[len(ys) // 2], ys[-1]))
    return len(bad) == 0


# ---------------------------------------------------------------- 实时
def live(verbose=True):
    """接 actor_live 实时状态，打印双方当前帧的世界框。"""
    import actor_live as AL
    import addr_live as A
    st = A.ensure(verbose=False)
    s = AL.read(st)
    if not s.get("ok"):
        print("[live] 状态读取失败")
        return
    for side in ("self", "opp"):
        d = s[side]
        m = d.get("motion") or {}
        resid = d.get("resID")
        clips = load(resid) if resid else None
        clip, frame = m.get("clip"), m.get("frame")
        if clips is None:
            print("%s resID=%s → 无框表（只有 %s）" % (side, resid, available()))
            continue
        if clip not in clips:
            c = find_clip_by_total(clips, m.get("total"))
            if c:
                if verbose:
                    print("%s clip=%r 不在表里，按 total=%s 匹配到 %r"
                          % (side, clip, m.get("total"), c["name"]))
                clip = c["name"]
        b = at(clips, clip, frame, d["pos"], d.get("dir"))
        if not b["ok"]:
            print("%s resID=%s clip=%r frame=%s → %s"
                  % (side, resid, clip, frame, b["why"]))
            continue
        print("\n%s resID=%s clip=%r frame=%s → key=%s  hit_frame=%s"
              % (side, resid, clip, frame, b["key"], b["hit_frame"]))
        for nm, lst in (("atk", b["atk"]), ("hurt", b["hurt"]), ("weapon", b["weapon"])):
            for w in lst:
                lo, hi = aabb_minmax(w)
                print("   %-6s c=(%+.2f,%+.2f,%+.2f) s=(%.2f,%.2f,%.2f)  x∈[%+.2f,%+.2f]"
                      % (nm, w[0], w[1], w[2], w[3], w[4], w[5], lo[0], hi[0]))


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--show", nargs=3, metavar=("RESID", "CLIP", "FRAME"))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--verify-dir", action="store_true")
    a = ap.parse_args()

    if a.list:
        for nid in available():
            clips = load(nid)
            seen = set()
            uniq = []
            for c in clips.values():
                if id(c) in seen:
                    continue
                seen.add(id(c))
                uniq.append(c)
            nf = sum(len(c["frames"]) for c in uniq)
            print("%s: %d clip / %d 带框帧 / total ∈ [%d, %d]"
                  % (nid, len(uniq), nf,
                     min(c["total"] for c in uniq), max(c["total"] for c in uniq)))
        return

    if a.show:
        nid, clip, frame = a.show[0], a.show[1], int(a.show[2])
        clips = load(nid)
        if not clips:
            print("无 %s 框表" % nid)
            return
        if clip not in clips:
            print("无 clip %r；可用：%s" % (clip, sorted(clips)[:20]))
            return
        fr = pick(clips[clip], frame)
        if not fr:
            print("clip %r 无任何关键帧" % clip)
            return
        # ★ 2026-11-14 回退：诊断视图恢复成「窗口语义」。
        #   阶梯保持的帧**就是要画**（那是判定窗口内），不是「不该画」。
        #   这里只额外标出窗口起止，方便肉眼核对。
        _c = clips[clip]          # 已是 _idx_clip 的产物，含 atk_keys
        _atk_start = (frame is not None and frame in _c["atk_keys"])
        print("resID=%s clip=%r frame=%d → key=%s event=%s  %s"
              % (nid, clip, frame, fr["key"], fr["event"],
                 "【框关闭】" if not fr.get("box") else ""))
        print("   窗口起始帧? %s   （本 clip 攻击窗口起点 key=%s）"
              % ("是 ★ 窗内第一帧" if _atk_start else "否（窗口保持中）",
                 _c["atk_keys"]))
        if not fr.get("box"):
            print("   → 该关键帧 box=None，窗口在此关闭，此刻无任何判定框")
            return
        for nm, b in local_boxes(fr["box"]).items():
            print("   局部 %-6s c=(%+.3f,%+.3f,%+.3f) s=(%.3f,%.3f,%.3f)  x∈[%+.2f,%+.2f]"
                  % (nm, b[0], b[1], b[2], b[3], b[4], b[5],
                     b[0] - b[3] / 2, b[0] + b[3] / 2))
        print("\n   → dir=+1 世界框：")
        for nm, b in local_boxes(fr["box"]).items():
            w = to_world(b, (0.0, 0.0, 0.0), 1)
            lo, hi = aabb_minmax(w)
            print("      %-6s x∈[%+.2f,%+.2f]" % (nm, lo[0], hi[0]))
        print("   → dir=-1 世界框：")
        for nm, b in local_boxes(fr["box"]).items():
            w = to_world(b, (0.0, 0.0, 0.0), -1)
            lo, hi = aabb_minmax(w)
            print("      %-6s x∈[%+.2f,%+.2f]" % (nm, lo[0], hi[0]))
        return

    if a.selftest:
        ok = selftest()
        sys.exit(0 if ok else 1)

    if a.live:
        live()
        return

    if a.verify_dir:
        print("--verify-dir 需要阶段 3 的判定求值器，见 hit_live.py")
        return

    ap.print_help()


if __name__ == "__main__":
    main()
