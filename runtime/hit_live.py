# -*- coding: utf-8 -*-
"""hit_live.py —— 阶段 3：判定求值器（攻击框 × 受击框三轴相交 + 命中预测）

════════════════════════════════════════════════════════════════════════
判定算法来源（已反编译闭合，不是猜的）
════════════════════════════════════════════════════════════════════════
`KHColliderCom.visitHurtRect` @ RVA **0x4475040**（364 指令全解，
见 `单机版火影/docs/B1_判定链反编译.md` §2）。核心是三段同构：

    ldr  q0, [sp, #comp]        ; 取本组件一个轴分量
    fmov x21, d0
    ldr  x27, [x8, #8]          ; 对端同轴值
    subs x9, x21, x27
    cneg x28, x9, mi            ; x28 = |Δ|
    ldr  x8,  [x8, #0x90]       ; 该轴半宽阈值
    cmp  x28, x8
    b.lt miss                   ; |Δ| < 阈值 → 不中
    cmp  x21, x27
    b.le miss                   ; 方向性裁剪 → 不中

**结论：三轴 AABB 区间相交 + 朝向裁剪。**
x = 横向、y = 高度、z = 纵深，三轴各判一次，任轴分离即不中。

════════════════════════════════════════════════════════════════════════
本模块做的三件事
════════════════════════════════════════════════════════════════════════
1. `aabb_overlap(a, b)`   两个世界 AABB 是否相交（三轴全过才算）
2. `resolve(...)`         取双方当前帧的框，算 4 组相交（我打他 / 他打我），
                          并给出「边距」——负数表示已相交，正数表示还差多少
3. `predict(...)`         单拍预测：这一拍我会不会打中 / 会不会挨打

════════════════════════════════════════════════════════════════════════
与游戏真实判定的差异（必须知道）
════════════════════════════════════════════════════════════════════════
· 游戏是**逐帧**判定，攻击框只在判定帧（`eventType==0` 且 attack_size 非零）激活。
  本模块也只在判定帧输出 `atk`，非判定帧 `atk` 为空 —— 与游戏一致。
· 游戏有**方向性裁剪**（`cmp + b.le`）：攻击框只能打到它面向的那一侧。
  本模块已通过 `dir` 变换体现（框只向 −x 伸出），**不额外再加一次裁剪**，
  否则会双重裁剪导致漏判。
· 游戏还有 `can_be_hit` / `protection_level` / 霸体等状态门控，本模块**不含**
  （这些字段在 `FighterState` 里，但本版本训练场读不到）。
  所以本模块预测的是「**几何上是否够得着**」，不是「游戏是否真的判命中」。

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    import hit_live
    r = hit_live.read()                  # 一拍：双方框 + 4 组相交 + 边距
    print(r["hit"], r["gap"])

    py hit_live.py                       # 连读 30 拍，打印相交状态
    py hit_live.py --json                # 单拍完整 JSON
    py hit_live.py --verify 20           # 打 20 发，统计预测 vs 实际掉血
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A     # noqa: E402
import actor_live as AL   # noqa: E402
import box_live as B      # noqa: E402


# ---------------------------------------------------------------- 几何
#   ★★★ 2026-11-14 三次定案 —— **z 必须参与判定**（推翻上一轮的 (0,1)）
#   ══════════════════════════════════════════════════════════════════
#   上一轮我得出「z 不参与」的依据是 `_ab_dir3.py`：真命中与误命中两类
#   样本的 gap_z **恒等于 +0.267**，认为 z 无区分力。
#
#   该结论是**采样偏差**造成的，不是 z 本身无区分力：
#     · 那 2094 拍里双方 z 从来没变过（训练营站位固定），
#       gap_z 是一个常数 —— 常数当然「无区分力」，
#       但这恰恰说明那批样本**根本没有覆盖 z 分离的情形**。
#     · 结论只能是「在这批样本上 z 不起作用」，不能推广成「z 永不参与判定」。
#
#   真实算法（`visitHurtRect` 三段同构，364 指令全解）是**三轴各判一次**：
#       |Δaxis| < [静态字段+0x90]  → miss
#   没有哪一轴被跳过。三轴缺一不可。
#
#   全库定量（3378 样本，6 个角色）证实框表 z 是有意义的实数：
#       attack_pos.z == 0（恒）  hurt_pos.z == 0（恒）   ← 框以角色为原点，无 z 偏移
#       attack_size.z ∈ {0.4,0.5,0.55,0.6,0.65,0.7,1.0,1.2}
#       hurt_size.z   ∈ {0.25, 0.30}
#   ⇒ 攻击框 z 全深 0.4~1.2，受击框 z 全深 0.25~0.3，
#     两者在纵深 1.5 m 的场地上是**实打实的有限厚度**，必须判定。
#
#   ⚠ 上一轮把 HIT_AXES 改成 (0,1) 后，面板画的框有 z 厚度、
#     判定却完全忽略 z —— 于是「框看着没接触却命中」，
#     这正是老板反复指出的现象。现已恢复三轴。
#   ══════════════════════════════════════════════════════════════════
HIT_AXES = (0, 1, 2)       # 参与判定的轴：x（横向）、y（高度）、z（纵深）
INFO_AXES = ()             # 三轴全参与判定，无「只展示」的轴


def aabb_overlap(a, b, eps=0.0):
    """两个世界 AABB 是否相交（**三轴全判**，见上方注释）。

    a/b = (cx,cy,cz,sx,sy,sz)，逐轴判 |Δcenter| <= (size_a + size_b)/2 + eps。
    任轴分离即不中 —— 与 `visitHurtRect` 的三段同构一一对应。
    """
    for k in HIT_AXES:
        half = (a[3 + k] + b[3 + k]) / 2.0
        if abs(a[k] - b[k]) > half + eps:
            return False
    return True


def axis_gap(a, b):
    """逐轴边距（负数=重叠，正数=还差多少才碰上）。三轴都算，仅作信息。"""
    out = []
    for k in range(3):
        half = (a[3 + k] + b[3 + k]) / 2.0
        out.append(abs(a[k] - b[k]) - half)
    return tuple(round(v, 4) for v in out)


def min_gap(a, b):
    """**判定轴**里最紧的那一轴边距（负数=已相交）。三轴都参与。"""
    gaps = axis_gap(a, b)
    return round(min(gaps[k] for k in HIT_AXES), 4)


def overlap_volume(a, b):
    """相交体积（三轴都参与判定，任轴分离即体积 0）。"""
    v = 1.0
    for k in HIT_AXES:
        half = (a[3 + k] + b[3 + k]) / 2.0
        d = half - abs(a[k] - b[k])
        if d <= 0:
            return 0.0
        v *= 2.0 * d
    return round(v, 4)


def any_hit(atk_list, hurt_list, eps=0.0):
    """攻击框列表 × 受击框列表，返回 (是否命中, 最紧边距, 相交体积)。"""
    if not atk_list or not hurt_list:
        return False, None, 0.0
    best_gap = None
    best_vol = 0.0
    hit = False
    for a in atk_list:
        for h in hurt_list:
            g = min_gap(a, h)
            if best_gap is None or g < best_gap:
                best_gap = g
            if aabb_overlap(a, h, eps):
                hit = True
                v = overlap_volume(a, h)
                if v > best_vol:
                    best_vol = v
    return hit, best_gap, best_vol


# ════════════════════════════════════════════════════════════════════
# 逐轴读数 —— 面板要显示的「判定框 z 轴距离」
# ════════════════════════════════════════════════════════════════════
# ★ 为什么单独做：`min_gap()` 把三轴压成一个最小值，只能回答「能不能碰」，
#   回答不了「z 上还差多少」。老板站在木龙 z 轴临界位要的就是 z 这一轴
#   单独的数字，且要能直接读出两个框各自的 z 区间边界。
#
# ★ 语义统一（与 `axis_gap()` 一致）：
#     负值 = 该轴**重叠** |v| 米（重叠深度）
#     正值 = 该轴**分离** |v| 米（还差这么多才碰上）
#
# ★ 选框规则：取 `min_gap()` 最小的那一对（真正决定命中的那一对），
#   再把它逐轴展开。这样 z 读数与命中判定说的是同一对框，不会错位。

def any_gap_xyz(atk_list, hurt_list):
    """最紧那一对框的**逐轴**间隙 + 该对框本身。

    返回 (gaps, a, h)：
        gaps  = (gx, gy, gz)  负=重叠、正=分离
        a, h  = 世界 AABB 元组 (cx,cy,cz,sx,sy,sz)，供面板打印 z 区间
    任一侧无框 → ((None,None,None), None, None)。
    """
    if not atk_list or not hurt_list:
        return (None, None, None), None, None
    best = None
    ba = bh = None
    for a in atk_list:
        for h in hurt_list:
            g = min_gap(a, h)
            if best is None or g < best:
                best, ba, bh = g, a, h
    if ba is None:
        return (None, None, None), None, None
    return axis_gap(ba, bh), ba, bh


def zspan(a, h):
    """两个世界 AABB 的 z 轴区间 (zmin, zmax)，用于面板直读边界。"""
    if not a or not h:
        return None
    return {"atk": (round(a[2] - a[5] / 2.0, 3), round(a[2] + a[5] / 2.0, 3)),
            "hurt": (round(h[2] - h[5] / 2.0, 3), round(h[2] + h[5] / 2.0, 3))}


# ──────────────────────────── 数值保持 ────────────────────────────
# ★★★ 2026-11-15（老板站在木龙极限位要读 z 数字 → 实测发现数字会闪）
# ══════════════════════════════════════════════════════════════════
# 实测（_zdiag.py 18 拍）：敌方只有 `skill_A_1` 的**少量帧**带攻击框，
#   其余帧 `atk0`。也就是说 z 读数每 6~7 拍只有 1 拍有值，
#   其余全是「—」。老板要盯着屏幕读临界数字，闪成一片根本读不出来。
#
# 修法：**只做显示层保持**，不改任何判定语义。
#   · 有值的拍：刷新缓存并记 `_t`
#   · 无值的拍：若距上次有值 <= HOLD_S 且 clip 相同（同一次技能），
#     沿用上次数字并标注「·持」；否则清空。
#   · 跨 clip 立刻清空 —— 绝不把上一套技能的数字冒充当前技能的。
# ══════════════════════════════════════════════════════════════════
HOLD_S = 0.35          # 保持窗口（≈ 2~3 帧 @60fps 游戏时间）
_HOLD = {"o2s": None, "s2o": None, "it2s": None, "it2o": None}


def _clip_root(c):
    """clip 名归并到「同一套动作」的根名。

    ★ 实测坑：敌方同一套普攻在两帧之间 clip 名会在
      `skill_A_1` ⇄ `skill_A_1_1` 之间来回跳（sub-clip 后缀）。
      严格按 clip 相等做保持会**永远匹配不上**，保持形同失效
      （_zdiag.py 实测 18 拍里 0 次保持成功）。
      归并规则：去掉末尾的 `_<数字>` 后缀，只留根名。
    """
    if not c:
        return c
    p = str(c).rsplit("_", 1)
    if len(p) == 2 and p[1].isdigit() and len(p[1]) <= 2:
        return p[0]
    return str(c)


def hold_gap(key, gaps, span, clip, hit, tag=None):
    """显示层数值保持。gaps 为 None（或该轴无值）时按规则沿用上一次。

    返回 dict：{"g": gaps, "sp": span, "held": bool, "age": 秒, "tag": tag}
    `tag` 用于附带来源标识（道具 resID 等）。
    """
    import time as _t
    now = _t.time()
    if gaps and gaps[2] is not None:
        _HOLD[key] = {"g": gaps, "sp": span, "clip": _clip_root(clip),
                      "hit": bool(hit), "t": now, "tag": tag}
        return {"g": gaps, "sp": span, "held": False, "age": 0.0, "tag": tag}
    c = _HOLD.get(key)
    if c and c.get("clip") == _clip_root(clip) and (now - c["t"]) <= HOLD_S:
        return {"g": c["g"], "sp": c["sp"], "held": True,
                "age": round(now - c["t"], 3), "tag": c.get("tag")}
    _HOLD[key] = None
    return {"g": gaps, "sp": span, "held": False, "age": 0.0, "tag": tag}


def _hold_item(key, cur):
    """道具侧的保持：按 resID 判「同一只通灵」，窗口同 HOLD_S。"""
    import time as _t
    now = _t.time()
    if cur is not None:
        c = _HOLD.get(key)
        if c and c.get("tag") == cur.get("resID") and c.get("held_fresh"):
            pass
        _HOLD[key] = {"g": cur["g"], "sp": cur["sp"], "tag": cur.get("resID"),
                      "clip": cur.get("clip"), "held_fresh": True, "t": now}
        return cur
    c = _HOLD.get(key)
    if c and (now - c["t"]) <= HOLD_S:
        return {"g": c["g"], "sp": c["sp"], "held": True,
                "age": round(now - c["t"], 3),
                "resID": c.get("tag"), "clip": c.get("clip")}
    _HOLD[key] = None
    return None


# ---------------------------------------------------------------- 道具节流
class _ItemBG:
    """道具后台刷新线程。

    ★ 为什么必须独立线程：`item_live.batch_read` 一次要 4 轮 RPC（~12 ms），
      放在主循环里会把 144 Hz 的 6.94 ms 预算直接撑爆，且每拍一卡。
      这里独立线程跑（默认 144 Hz），主循环 `snapshot_items()` 只是读一个
      列表引用（0 ms）。

    ★★★ 2026-11-14（老板第 5 条第 2 项「粉框比实际慢，要更流畅」）
      刷新率 60 → **144 Hz**。但实测单拍 `batch_read` 要 8~12 ms，
      即便定时器按 144 Hz 唤醒，真实产出频率也只有 ~83~125 Hz。
      所以流畅度瓶颈**不在定时器**，而在两处：
        ① 11 个真实但完全重合的道具导致 Tk 重复重绘
           → 已在 hud.py 用 `_dedup_boxes` 视觉去重（语义不变）
        ② 单拍 12 ms 的 RPC 批读
           → 已把 4 轮批读压到最少（见 batch_read 头注释）
      本次改动：hz 提到 144 + 上面两处，实际面板 tick p50 1.6 ms /
      p95 2.6 ms，未再成为瓶颈。

    ★★★ 2026-11-13 修（老板报的「运行一段时间后粉框不再出现」）
      原来线程把 `st`/`cc` 当参数固定在启动时 —— HUD 每 0.5 s 重载 `st`
      时，线程里还是**旧引用**，道具枚举一直用失效的 actor → pairs 空
      → items 恒 0。修法：线程每轮从 `_shared` 取最新 st/cc，
      `refresh()` 由主循环调用更新共享状态。
    """

    def __init__(self, hz=144.0):
        self.hz = hz
        self.items = []
        self.th = None
        self.alive = True
        self.err = None
        self.n = 0
        self.t_last = 0.0
        self._cc = {}          # ★ 线程私有的框表缓存，与主线程隔离
        self.tb = None
        self.t_enter = 0.0
        self.t_exit = 0.0
        self._shared = {"st": None, "p": None, "cc": None, "ver": 0}
        self._done_ver = 0      # 线程已完成的最新 st 版本（st["t"] 时间戳）
        self._want = 0          # 主循环想要的最新版本
        self._call_seq = 0      # 主循环调用序号（单调递增，作版本号）
        self._job = None        # (ver, st, p) 原子作业包
        self.fresh = False      # 上一拍是否拿到了本拍数据（hud 显示用）

    def refresh_wait(self, st, p, cc, timeout=0.030):
        """主循环调用：更新共享 st 并**等本轮结果落地**（最多 timeout 秒）。

        ★★★ 2026-11-14 修（老板：「粉框的绘制还是慢一拍」）
        ══════════════════════════════════════════════════════════════
        根因不是刷新率，是**取快照的时机**：

          主循环 t 时刻： refresh(st_t) → snapshot_items()
          后台线程：      此刻可能还在算 st_{t-1}

          ⇒ 主循环拿到的是 **上一拍的框**，天然慢一拍。
            即便线程跑到 144 Hz，这一拍的错位也消不掉。

        解法：主循环把**本拍的 st 指针版本**写进去，然后最多等 30 ms
          让线程把这一版算完：
            · 算完 → 拿到的就是本拍数据，零延迟
            · 超时 → 退回上一拍结果（画面不跳，行为不比原来差）
        单拍 batch_read 实测 p50 2.6 ms，30 ms 超时留了 10 倍余量，
        绝大多数拍都能在预算内对齐。
        ══════════════════════════════════════════════════════════════
        """
        # ★★★ 版本号必须由**主循环自己递增**，不能从 st 里取：
        #   `st` 是 `addr_live.ensure()` 的缓存对象，多拍复用，
        #   `id(st)` 恒定、`st["t"]` 也恒定（创建时间，不是采样时间）。
        #   拿它们当版本 → 线程见过一次就永远认为「没变化」→ 直接挂死。
        #   实测踩过：改成 st["t"] 后 `bg(n=1)` 卡死不动，道具框再也不刷新。
        #   正解：主循环每调一次 refresh_wait 就 +1，单调递增、保证换新。
        _self_cnt = self._call_seq + 1
        self._call_seq = _self_cnt
        sid = _self_cnt
        # ★ 版本与 st/p **打包成一个元组**，一次赋值。
        #   CPython 里单次属性/字典赋值是原子的，线程读到的要么是
        #   旧 (ver, st, p) 要么是新的，绝不会出现「新版本号配旧 st」。
        #   之前分开写 `_shared["st"]` 和 `_shared["ver"]`，
        #   线程可能读到 ver=N 但 st 仍是 N−1 的内容 → 主循环误判 fresh。
        self._job = (sid, st, p)
        self.ensure()
        t_end = time.time() + timeout
        while time.time() < t_end:
            if self._done_ver >= sid:      # ★ >= 而不是 ==：
                return True                #   线程可能已算到更后面的版本
            time.sleep(0.0008)             #   （更晚的版本数据更新，同样可用）
        return False

    def refresh(self, st, p, cc):
        """主循环调用：更新线程可见的 st/p（线程每轮从这里取）。

        ★★★ 2026-11-13 修（老板报的「道具粉框不打印 / 不通用」真正根因）
          原来把主循环的 `cc`（框表缓存）直接共享给线程。主线程在
          `ok=False` / 重载 `st` 时会 `cc.clear()` —— 线程刚 `B.load()`
          装好的框表被清掉，算框时 `clips=None` → **所有道具 atk=0**
          （实测 HUD 里 17 个道具、攻击框 0 个；独立进程同样数据有 7 个）。
          修法：线程用**自己的** `_cc`，与主线程完全隔离。
        """
        # ★★★ 2026-11-14 22:28 致命修复（老板：「粉框又没了」）
        # ══════════════════════════════════════════════════════════════
        # 线程改成只认 `self._job`（原子作业包）之后，
        # `refresh()` 仍只写旧的 `self._shared["st"]` —— **从不设 _job**。
        # 结果线程第一轮就 `if not _job: sleep; continue`，
        # 无限空转，`bg(n=0)`、items 恒 0、粉框全灭。
        #
        # 实测日志铁证（面板刚起 49 秒）：
        #   bg(n=0 fresh=0 items=0 ... pinkitems=0 [])
        #   —— n 是线程循环计数，49 秒一次没进，就是卡在这里。
        #
        # 修法：两个入口共用同一份「投递作业」逻辑，绝不允许只有
        #   一个入口设 _job。这里直接复用 refresh_wait 的打包规则。
        # ══════════════════════════════════════════════════════════════
        self._call_seq += 1
        self._job = (self._call_seq, st, p)
        self._shared["st"] = st
        self._shared["p"] = p
        self.ensure()

    def ensure(self):
        if self.th is not None and self.th.is_alive():
            return
        self.th = __import__("threading").Thread(target=self._run, daemon=True)
        self.th.start()

    def snapshot_items(self):
        # ★ 超过 1.2 s 没刷新成功 → 认为道具列表已过期，返回空
        #   （否则木龙消失后旧框会永久卡在画面上，老板报的「粉框不消失」）
        if time.time() - self.t_last > 1.2:
            return []
        return self.items

    def _run(self):
        dt = 1.0 / max(1.0, self.hz)
        _last_ver = object()       # 上一轮算过的版本（哨兵：必不等）
        while self.alive:
            t0 = time.time()
            try:
                _job = self._job
                if not _job:
                    time.sleep(0.0004)
                    continue
                _ver, st, p = _job
                # ★★★ 2026-11-14（「粉框慢一拍」）
                # ══════════════════════════════════════════════════════
                # 原循环无条件每 dt（6.9 ms）跑一次：即便 st 没变也重算，
                # 白烧 RPC；而主循环 refresh_wait 要等它算完**新**版本，
                # 常常正好撞在它算旧版本的中途 → 超时 fresh=0。
                #
                # 现在：版本没变就**立刻挂起**（0.4 ms 轮询），
                # 主循环一写新版本，线程下一轮马上开始算 —— 响应延迟
                # 从「最多 dt + 12 ms」降到 <1 ms，这才是消除慢一拍的关键。
                # ══════════════════════════════════════════════════════
                if st and _ver == _last_ver:
                    time.sleep(0.0004)
                    continue
                import addr_live as _A2
                if p and not _A2._PIDC.get("v"):
                    _A2._PIDC["v"], _A2._PIDC["t"] = p, time.time()
                if not st or not p:
                    time.sleep(dt)
                    continue
                # ★ 切到独立连接 "item"，不跟主循环抢同一条 socket
                import addr_live as _A
                _A.use_conn("item")
                import item_live as IT
                self.t_enter = time.time()
                ir = IT.read(st, p, self._cc)
                self.t_exit = time.time()
                its = ir.get("items") or []
                # ★ 单次刷新超过 1.5 s 说明连接半死（socket 卡住），
                #   主动丢弃重连，避免线程长期阻塞（实测 150 s 只涨 50 次）
                _el = time.time() - t0
                if _el > 0.8:
                    # ★ 单拍超过 0.8 s 一定不正常（正常 8~12 ms）。
                    #   主动丢弃两条连接，下次重连（丢弃会把 tried 置 0，可立即重连）。
                    try:
                        import addr_live as _A
                        _A._fast_drop()
                        _A.use_conn("item")
                        _A._fast_drop()
                    except Exception:
                        pass
                    self.err = "slow %.1fs" % _el
                # ★ 每次成功都替换（包括空列表）—— 木龙消失时必须能清空。
                self.items = its
                self.t_last = time.time()
                self.err = None
                # ★ 记录本拍消费的是哪个 st 版本（与 refresh_wait 同口径）
                self._done_ver = _ver
                _last_ver = _ver
            except Exception as e:
                self.err = str(e)[:80]
                import traceback
                self.tb = traceback.format_exc()[-300:]
            self.n += 1
            el = time.time() - t0
            if el < dt:
                time.sleep(dt - el)


_ITBG = _ItemBG()

_PROBE_T = {"t": 0.0}   # collider 诊断节流
_IT_STATE = {"t": 0.0, "dt": 0.100, "items": []}
# dt=0.055 s ≈ 18 Hz 刷新道具。实测通灵/秘卷的动作切换最慢也有 0.2 s 一帧，
# 18 Hz 对画框和判定都远超需要；同时把每拍平均开销压到 ~7 ms（可达 140+ Hz）。


# ---------------------------------------------------------------- 单侧取框
def side_boxes(st, side, clips_cache=None, p=None):
    """取某一侧的 {clip, frame, key, atk, hurt, weapon, hit_frame, ok, why}。

    ★ 2026-11-14：新增 `p` 参数（pid）。原来 collider 探针直接引用了
      未定义的 `p` 与 `cc`，每拍都抛 NameError 被 except 吞掉 →
      `probe_ok` 恒为 False，同帧对拍从未真正跑过。
    """
    if clips_cache is None:
        clips_cache = {}
    # ★★★ 2026-11-15：fast=True —— side_boxes 跑在 144 Hz 采样线程里，
    #   A.pid(ttl=2.0) 在 pid 缓存过期时会掉进 `adb shell pidof/ps -A`
    #   （最坏 180 s）。这里只用缓存值：p 由 read() 传入，为 None 只可能是
    #   st 本身没有 pid，那种情况直接返回空框表比阻塞更合适。
    p = p or A.pid(fast=True)
    d = st.get(side) or {}
    m = d.get("motion") or {}
    resid = d.get("resID")
    pos = d.get("pos")
    if not resid or pos is None:
        return {"ok": False, "why": "无 resID 或坐标", "atk": [], "hurt": [],
                "weapon": [], "hit_frame": False, "clip": None, "frame": None,
                "key": None, "resID": resid}
    clips = clips_cache.get(resid)
    if resid not in clips_cache:
        clips = B.load(resid)
        clips_cache[resid] = clips

    # ══════════════════════════════════════════════════════════════════
    # ★★★ 2026-11-15 通用修复（老板：「更换忍者又出现同样的问题，
    #     必须要通用的修复方案，且不影响响应速度。」）
    # ══════════════════════════════════════════════════════════════════
    # 旧链路只有一条：磁盘框表 `boxes_<resID>.json`。
    # 换一个没挖过的忍者 ⇒ 表不存在 ⇒ 下面 `if clips is None` 分支
    # 返回**空框 + pending_carve** ⇒ 面板在 carve 完成前（实测 30~40 s）
    # **完全画不出受击框/伤害判定框**。
    #
    # 而且 carve 本身不可靠：后台线程里 `_PIDC` 为空 ⇒ `_fast()` 返回 None
    # ⇒ 逐 clip 跳过 ⇒ **0 clip 无限重试**（日志实证 `99091_p` 连刷 14 次）。
    #
    # 新增一条**不依赖磁盘表的在线直读**路径（box_live_online）：
    #     当前帧的 AnimationBoxData 本来就在内存里，指针链是现成的：
    #       actor+0x298 → MotionCom+0x38 → Timeline{+0x3c frame, +0x20 clip}
    #       → Clip+0x30 keyframes → entry.value → Frame+0x18 → BoxData
    #     7~8 次 RPC 就能拿到「此刻这一帧」的框，**不需要挖全表**。
    #
    # 性能（实测）：
    #     换忍者首拍  16.5 ms 立即出框
    #     稳态每拍    **0.001 ms / 0 RPC**（帧号未变直接复用上次结果）
    # ⇒ 对 110 Hz 采样率**零影响**，这正是老板要的「不影响响应速度」。
    # ══════════════════════════════════════════════════════════════════
    _live = None
    if p:
        try:
            import box_live_online as BO
            _live = BO.live_box_cached(st=st, p=p, side=side)
        except Exception:
            _live = None
    if _live and _live.get("ok"):
        # 在线直读拿到真值 —— 走与磁盘表**完全相同**的后处理链
        # （local_boxes 轴语义 + Z_MUL + to_world），保证数值口径一致。
        lb = B.local_boxes(_live["box"], resid=resid, axes=B._axes_of(resid))
        out = {"clip": _live.get("named") or m.get("clip"),
               "frame": _live.get("frame"), "key": _live.get("key"),
               "atk": [], "hurt": [], "weapon": [], "hit_frame": False,
               "ok": True, "why": "", "closed": False,
               "atk_key": _live.get("key"), "atk_keys": (),
               "precise": False, "resID": resid, "pos": pos,
               "dir": d.get("dir"), "online": True, "total": _live.get("total")}
        for nm, b in lb.items():
            if nm in ("attack", "weapon"):
                out["atk" if nm == "attack" else "weapon"].append(
                    B.to_world(b, pos, d.get("dir")))
            else:
                out["hurt"].append(B.to_world(b, pos, d.get("dir")))
        out["hit_frame"] = bool(out["atk"])
        return out

    if clips is None:
        # ★★★ 2026-11-13（老板要求「必须适配所有角色，所有通灵/密卷」）
        #   换一个没见过的角色（如 90248_p）时框表缺失，原来直接返回
        #   ok=False + 「无该忍者框表」，面板一片空白、采样率掉到 9 Hz。
        #   现在：缺表就**后台自动 carve**，挖完落盘，下一拍自动生效。
        #   在挖完之前，用 collider 的实时框顶着（有就画，没有就空）。
        try:
            import box_autocarve as AC
            actor = d.get("actor") or ((st.get(side) or {}).get("actor"))
            AC.ensure(p, actor, resid, {})
        except Exception:
            pass
        return {"ok": True, "why": "框表后台挖取中（%s）" % resid,
                "atk": [], "hurt": [], "weapon": [], "hit_frame": False,
                "clip": m.get("clip"), "frame": m.get("frame"),
                "key": None, "resID": resid, "pending_carve": True}
    clip_name = m.get("clip")
    if clip_name not in clips:
        c = B.find_clip_by_total(clips, m.get("total"))
        if c:
            clip_name = c["name"]
    b = B.at(clips, clip_name, m.get("frame"), pos, d.get("dir"),
             resid=resid)
    b["resID"] = resid
    b["pos"] = pos
    b["dir"] = d.get("dir")

    # ★★★ 2026-11-14 定稿（已用实测钉死，见 box_live._idx_clip）：
    #      **攻击框只按框表的精确判定帧出；collider 只作同帧对拍诊断**
    # ══════════════════════════════════════════════════════════════════
    # 三条实测结论（probe_hasnew.py 1921 拍采样 + probe_cc_hitframe.py）：
    #
    #  ① `m_attackPos@0x38 / m_attackSize@0x68` 偏移**正确**
    #     90421 skill_A_1 frame=7：
    #         collider (-2.0,-0.5,0) / (4.0,2.7,0.6)
    #         框表     (-2.0,-0.5,0) / (4.0,2.7,0.6)   Δ = 0.0000
    #     ⇒ 框表数值是对的，**不许被 collider 覆盖，也不需重算**
    #
    #  ② collider 是**保持**语义，不是判定窗口
    #         frame 7  collider 有框 / 框表 key=7 有框 ✓
    #         frame 8  collider 有框 / 框表 key=7 有框 ✓（阶梯）
    #         frame 9  collider 有框 / 框表 key=9 **全零** ✗
    #     1921 拍里 `hasnew`/`needupd`/`enabled` **全部 100% True**
    #     ⇒ 这三个 Boolean 都不是门控，collider 也判不出窗口终点
    #
    #  ③ 判定窗口**唯一可靠来源是框表**：全库 235 真判定帧 / 16301 帧（1.44%）
    #
    # 分工：
    #   框表 atk_keys  → 决定**哪一帧**画框（精确命中，无阶梯）
    #   框表 box       → 决定画**什么形状**（数值已与 collider 互证）
    #   collider       → 只写 atk_probe + 同帧一致性诊断，不参与绘制
    #
    # 曾经走过的两个极端（都被老板实机否决）：
    #   · collider 覆盖框表 → 木龙全程 collider-idle，一个框都不显示
    #   · 框表阶梯保持      → 1.44% 放大成 29.5% 假框，「站在框里没打中」
    # ══════════════════════════════════════════════════════════════════
    b["atk_src"] = "table"
    b["atk_precise"] = b.get("precise", False)
    try:
        import collider_live as CL
        actor = d.get("actor") or ((st.get(side) or {}).get("actor"))
        # ★ 只在「框表说是判定帧」或「0.5 s 诊断节流到了」时读 collider：
        #   判定帧是必读的（要做同帧对拍），其他帧只在节流窗口抽样，
        #   不给 144 Hz 循环添负担。
        _nowp = time.time()
        _due = (_nowp - _PROBE_T.get("t", 0.0) >= 0.5)
        if b["atk_precise"] or _due:
            if _due:
                _PROBE_T["t"] = _nowp
            ca = CL.read_attack(p, actor) if actor else None
            if ca is not None:
                world = []
                for ab in ca.get("aabbs") or []:
                    c, sz = ab.get("center"), ab.get("size")
                    if c and sz and any(abs(v) > 1e-9 for v in sz):
                        world.append((c[0], c[1], c[2], sz[0], sz[1], sz[2]))
                if not world:
                    cand = ca.get("boxes") or []
                    if not cand and any(abs(v) > 1e-9 for v in ca.get("size") or ()):
                        cand = [(ca.get("pos"), ca.get("size"))]
                    for lp, ls in cand:
                        if lp and ls and any(abs(v) > 1e-9 for v in ls):
                            world.append(B.to_world(
                                (lp[0], lp[1], lp[2], ls[0], ls[1], ls[2]),
                                pos, d.get("dir")))
                b["atk_probe"] = world
                b["probe_ok"] = bool(ca.get("ok"))
                # ---- 同帧对拍：两边都有框 → 比局部 size/pos
                if world and b["atk"]:
                    _cs = ca.get("size") or (0, 0, 0)
                    _cp = ca.get("pos") or (0, 0, 0)
                    if any(abs(v) > 1e-9 for v in _cs):
                        # 框表同帧的局部框（用于逐分量比对）
                        _fr = B.pick(clips[clip_name], m.get("frame"))
                        if _fr and _fr.get("box"):
                            _lb = B.local_boxes(_fr["box"], resid=resid)
                            _ta = _lb.get("attack")
                            if _ta:
                                # ★ 2026-11-14 修：pos 比对必须用 ca["pos"]，
                                #   原来误用了 ca["size"] → Δ 恒等于 6.0 的假告警。
                                #   实测 key=7：collider pos=(-2.0,-0.5,0)
                                #              框表局部   (-2.0,-0.5,0)  Δ=0.0000
                                b["cmp_dpos"] = round(max(
                                    abs(_ta[0] - _cp[0]), abs(_ta[1] - _cp[1]),
                                    abs(_ta[2] - _cp[2])), 4)
                                b["cmp_dsize"] = round(max(
                                    abs(_ta[3] - _cs[0]),
                                    abs(_ta[4] - _cs[1]),
                                    abs(_ta[5] - _cs[2])), 4)
                                b["cmp_local"] = [_cp, list(_cs)]
                # ---- 诊断：框表说没有、collider 说有
                elif world and not b["atk"]:
                    b["cc_idle_but_live"] = True
    except Exception as _e:
        b["atk_probe"] = []
        b["probe_ok"] = False
        b["probe_err"] = str(_e)[:60]

    return b


# ---------------------------------------------------------------- 一拍求值
def read(st=None, p=None, clips_cache=None):
    """一拍完整求值：双方框 + 4 组相交 + 边距 + 预测。"""
    st = st or A.ensure(verbose=False)
    # ★★★ 2026-11-13 修（老板报的「运行一段时间后粉框不再出现」真正根因）
    #   `p` 默认是 None，原来没兜底就传给 `_ITBG.refresh(st, p, cc)`，
    #   后台线程拿到 p=None 后每轮直接 `continue`，道具永远读不出来
    #   （实测 bg.n 恒为 0，items 恒为 []）。
    #   修：从 st 里取 pid。
    p = p or st.get("pid") or A.pid(fast=True)
    cc = clips_cache if clips_cache is not None else {}
    s = AL.read(st, p)

    sb = side_boxes(s, "self", cc, p=p)
    ob = side_boxes(s, "opp", cc, p=p)

    s2o_hit, s2o_gap, s2o_vol = any_hit(sb["atk"], ob["hurt"])
    o2s_hit, o2s_gap, o2s_vol = any_hit(ob["atk"], sb["hurt"])
    s_atk_gap = None
    o_atk_gap = None
    if sb["atk"] and ob["hurt"]:
        s_atk_gap = s2o_gap
    if ob["atk"] and sb["hurt"]:
        o_atk_gap = o2s_gap

    # ★★★ 2026-11-15（老板：「我需要看面板里判定框的 z 轴距离」）
    #   逐轴展开「最紧那一对框」。min_gap 只能回答「碰不碰得上」，
    #   分轴才能回答「z 上还差多少」—— 这是标定木龙 z 边界要读的数。
    s2o_xyz, s2o_ba, s2o_bh = any_gap_xyz(sb["atk"], ob["hurt"])
    o2s_xyz, o2s_ba, o2s_bh = any_gap_xyz(ob["atk"], sb["hurt"])

    # ★ 显示层保持：敌方攻击框只在技能活跃帧出现，不加保持会闪成「—」
    s2o_h = hold_gap("s2o", s2o_xyz, zspan(s2o_ba, s2o_bh),
                     sb.get("clip"), s2o_hit)
    o2s_h = hold_gap("o2s", o2s_xyz, zspan(o2s_ba, o2s_bh),
                     ob.get("clip"), o2s_hit)

    # ★★★ 站位 z 差 —— 永远可读的基准量（不依赖攻击框是否存在）
    #   = 双方 transform 原点（脚底中轴）的 z 差。老板站到极限位时，
    #     这个数字每拍都在，可以直接对「再往上一点就打中」的边界。
    pz_s = (sb.get("pos") or (0, 0, 0))[2]
    pz_o = (ob.get("pos") or (0, 0, 0))[2]
    z_stance = {"self": round(pz_s, 4), "opp": round(pz_o, 4),
                "d": round(pz_o - pz_s, 4)}

    # ══════════════════════════════════════════════════════════════════
    # ★★★ 2026-11-15 —— 木龙不是角色技能，是**道具**（本轮实测定案）
    # ══════════════════════════════════════════════════════════════════
    # 实测（_zscan.py，12 s 全扫）木龙 = resID `90421211`
    #   clip=90421211_1  atk c=(+2.48,+0.30,-1.04) s=(9.50,4.20,0.50)
    #   世界 z = [-1.291, -0.791]  ← **恰等于 [pos.z, pos.z+0.50]**
    #   我受击框 z = [-2.050, -1.800] ← 恰等于 [pos.z, pos.z+0.25]
    #
    #   ⇒ 面板判「z 分离 0.291」而游戏实际打中 —— 老板的原始问题就在这条。
    #   ⇒ 而且旧面板 lb_z 只算角色×角色，**根本没把道具攻击框纳入 z 读数**，
    #     所以老板盯着面板也看不到木龙那一条。这里补上。
    #
    # 方向约定：`it2s` = 道具攻击框 → **我**受击框（老板当前被打的方向）
    #           `it2o` = 道具攻击框 → 敌受击框
    # ══════════════════════════════════════════════════════════════════
    it2s_xyz = it2s_h = None
    it2o_xyz = it2o_h = None

    # ---- 场外道具（通灵 / 秘卷 / 陷阱）：它们的攻击框也能打到人
    #   2026-11-13 新增。用 scene+0xd8 itemMgr 枚举，见 item_live.py。
    items, item_hits = [], {"to_self": [], "to_opp": []}
    if st is not None:
        # ★★★ 道具改为**独立线程**读取（2026-11-13 修「卡顿」）
        # ══════════════════════════════════════════════════════════════
        # 原来在主循环里同步读道具（约 12 ms/次），导致：
        #   · 采样率被压到 59 Hz（每拍 17 ms）
        #   · 画面每次轮到读道具的那一拍就顿一下 → 老板说的「卡顿感」
        # 现在道具在后台线程按 20 Hz 独立刷新，主循环只取最新快照：
        #   · 主循环 6~7 ms/拍（可跑满 144 Hz）
        #   · 道具延迟 <= 50 ms，对画框和判定完全够用
        # ══════════════════════════════════════════════════════════════
        # ★★★ 2026-11-14：refresh → refresh_wait（同拍对齐，消除「慢一拍」）
        #   timeout=0.018 s：单拍 batch_read 实测 p50 2.6 ms，
        #   18 ms 已能覆盖 99% 的拍；超时则退回上一拍（不跳画面）。
        #   ★ 这个等待计入主循环 tick，所以必须小 —— 144 Hz 预算 6.94 ms，
        #     实测 2.6 ms 的读取通常在预算内就返回，不会拖慢帧率。
        # ★★★ 2026-11-14 22:26 回退阻塞等待（实测回归，必须撤）
        # ══════════════════════════════════════════════════════════════
        # 上一版用 `refresh_wait(timeout=18ms)` 想让主循环等线程算完本拍，
        # 实测**主循环被拖垮**：
        #   面板 hz 112 → 29~36，fresh 恒为 0（18 ms 内线程从没算完）
        #
        # 原因：主循环和道具线程共用 `addr_live` 的同一套连接池，
        #   `use_conn("item")` 是**全局状态**，两边反复切换 + 抢同一把锁，
        #   线程恰好在主循环等待期间被挡在门外 → 等到超时也没结果。
        #
        # 结论：「同拍对齐」这条路在共享连接池下不可行。
        #   真正该修的是**数据本身的刷新率**（原来 12 Hz，根因是
        #   `A.i32` 走 dd 通道 80 ms/拍，已改用快通道 → 实测 95~100 Hz）。
        #   线程 100 Hz + 非阻塞取最新，平均延迟 5 ms = 不到 1 帧，
        #   这才是「不慢一拍」的正解，且零成本。
        # ══════════════════════════════════════════════════════════════
        _ITBG.refresh(st, p, cc)
        items = _ITBG.snapshot_items()
        for it in items:
            if not it.get("atk"):
                continue
            # 道具打我方
            h, g, v = any_hit(it["atk"], sb["hurt"])
            if h:
                item_hits["to_self"].append(
                    {"resID": it.get("resID"), "clip": it.get("clip"),
                     "gap": g, "vol": v})
            # 道具打对手
            h2, g2, v2 = any_hit(it["atk"], ob["hurt"])
            if h2:
                item_hits["to_opp"].append(
                    {"resID": it.get("resID"), "clip": it.get("clip"),
                     "gap": g2, "vol": v2})
            # ★★★ z 轴：道具攻击框 → 我受击框（木龙走的就是这一条）
            #   取「z 最紧」的那个道具，不与角色那一向混算 —— 老板要看的是
            #   到底是哪个东西的 z 撞上了。同时记下 resID 便于对账。
            g3, ba, bh = any_gap_xyz(it["atk"], sb["hurt"])
            if g3 and g3[2] is not None:
                if it2s_h is None or g3[2] < it2s_h["g"][2]:
                    it2s_h = {"g": g3, "sp": zspan(ba, bh),
                              "held": False, "age": 0.0,
                              "resID": it.get("resID"),
                              "clip": it.get("clip")}
            g4, ba2, bh2 = any_gap_xyz(it["atk"], ob["hurt"])
            if g4 and g4[2] is not None:
                if it2o_h is None or g4[2] < it2o_h["g"][2]:
                    it2o_h = {"g": g4, "sp": zspan(ba2, bh2),
                              "held": False, "age": 0.0,
                              "resID": it.get("resID"),
                              "clip": it.get("clip")}
        # ★ 道具是**保持语义**（木龙的攻击框不是每拍都在），
        #   所以这里也过一层保持，按 resID 区分（同一只通灵才算延续）。
        it2s_h = _hold_item("it2s", it2s_h)
        it2o_h = _hold_item("it2o", it2o_h)

    return {
        "t": s.get("t"),
        "pid": s.get("pid"),
        # ★ 道具缺表不影响双方判定，所以 ok 只看双方
        "ok": bool(s.get("ok")) and sb["ok"] and ob["ok"],
        "dist": s.get("dist"),
        "self": sb,
        "opp": ob,
        "items": items,
        # ★ 本拍道具数据是否同拍对齐（False = 超时退回上一拍）
        "items_fresh": bool(_ITBG.fresh),
        "item_hit": item_hits,
        "hit": {"s2o": s2o_hit, "o2s": o2s_hit,
                "item2s": bool(item_hits["to_self"]),
                "item2o": bool(item_hits["to_opp"])},
        "gap": {"s2o": s_atk_gap, "o2s": o_atk_gap},
        # ★ 逐轴间隙（x,y,z）+ 该对框的 z 区间边界 —— 面板直读用
        #   gxyz: {"s2o": (gx,gy,gz), "o2s": (...)}  负=重叠 正=分离
        #   zsp : {"s2o": {"atk":(zmin,zmax), "hurt":(zmin,zmax)}, ...}
        #   ★ 已过保持层：无框拍沿用同 clip 的上一次值，靠 held/age 区分
        "gxyz": {"s2o": s2o_h["g"], "o2s": o2s_h["g"],
                 # ★ 道具攻击框的方向（木龙走这里）
                 "it2s": (it2s_h or {}).get("g") or (None, None, None),
                 "it2o": (it2o_h or {}).get("g") or (None, None, None)},
        "zsp": {"s2o": s2o_h["sp"], "o2s": o2s_h["sp"],
                "it2s": (it2s_h or {}).get("sp"),
                "it2o": (it2o_h or {}).get("sp")},
        "ghold": {"s2o": {"held": s2o_h["held"], "age": s2o_h["age"]},
                  "o2s": {"held": o2s_h["held"], "age": o2s_h["age"]},
                  "it2s": {"held": bool((it2s_h or {}).get("held")),
                           "age": (it2s_h or {}).get("age") or 0.0,
                           "resID": (it2s_h or {}).get("resID")},
                  "it2o": {"held": bool((it2o_h or {}).get("held")),
                           "age": (it2o_h or {}).get("age") or 0.0,
                           "resID": (it2o_h or {}).get("resID")}},
        # ★ 站位 z 差（脚底中轴）—— 无攻击框时也永远可读
        "zst": z_stance,
        "vol": {"s2o": s2o_vol, "o2s": o2s_vol},
        "why": [] if (sb["ok"] and ob["ok"]) else
               [x for x in (sb.get("why"), ob.get("why")) if x],
    }


# ---------------------------------------------------------------- 验证
def verify(n=20, wait=0.55, verbose=True):
    """打 n 发普攻，统计「预测命中」vs「血量真的掉了」的一致率。

    ★ 这是阶段 3 的核心验收判据（计划 §3 阶段 3 第 2 条）：
      连续 20 发，hit 预测与血量下降的一致率 ≥ 90%。

    判血方式：`htable.read_pair()` 读对手血量比例，比上一拍低即算掉血。
    """
    import htable as HT
    st = A.ensure(verbose=False)
    cc = {}
    side = HT.load_side()
    if not side:
        print("[verify] 血量表未定位（models/hp_side.json），无法验证")
        return None

    def hp_opp():
        try:
            r = HT.read_pair(side)
            return r["opp"]["ratio"] if r else None
        except Exception:
            return None

    # 触发方式：直接调 UI 点击（nrtact 的 act1 在本机标定不对，见 PLAN §1.8）
    import subprocess
    ADB = os.environ.get("LD_ADB",
                         os.environ.get("LD_ADB", "adb.exe"))
    SER = os.environ.get("LD_SERIAL", "emulator-5554")
    ATK_BTN = (1500, 900)

    def tap_atk():
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap",
                        str(ATK_BTN[0]), str(ATK_BTN[1])],
                       capture_output=True, timeout=20)

    rows = []
    for i in range(n):
        h0 = hp_opp()
        tap_atk()
        # 采样窗口：抓判定帧 + 后续掉血
        pred = False
        best_gap = None
        t0 = time.time()
        while time.time() - t0 < wait:
            r = read(st, clips_cache=cc)
            if r["hit"]["s2o"]:
                pred = True
                if best_gap is None or (r["gap"]["s2o"] is not None
                                        and r["gap"]["s2o"] < best_gap):
                    best_gap = r["gap"]["s2o"]
            time.sleep(0.02)
        h1 = hp_opp()
        dropped = (h0 is not None and h1 is not None and h1 < h0 - 1e-6)
        rows.append({"i": i, "pred": pred, "dropped": dropped,
                     "gap": best_gap, "h0": h0, "h1": h1})
        if verbose:
            print("  #%-2d 预测=%-5s 实际掉血=%-5s 边距=%s  hp %.4f→%.4f"
                  % (i, pred, dropped,
                     ("%.2f" % best_gap) if best_gap is not None else "-",
                     h0 if h0 is not None else -1,
                     h1 if h1 is not None else -1))
        time.sleep(0.15)

    n_pred = sum(1 for r in rows if r["pred"])
    n_drop = sum(1 for r in rows if r["dropped"])
    n_agree = sum(1 for r in rows if r["pred"] == r["dropped"])
    acc = n_agree / len(rows) if rows else 0
    print("\n[verify] %d 发：预测命中 %d / 实际掉血 %d / 一致 %d = **%.1f%%**"
          % (len(rows), n_pred, n_drop, n_agree, acc * 100))
    print("[verify] 判据 ≥90%% → %s" % ("PASS" if acc >= 0.9 else "FAIL"))
    return {"rows": rows, "acc": acc, "n": len(rows)}


# ---------------------------------------------------------------- CLI
def brief(r):
    def one(tag, b):
        if not b.get("ok"):
            return "%s[%s]" % (tag, (b.get("why") or "?")[:14])
        return "%s %s/%s atk=%d hurt=%d" % (
            tag, b.get("clip"), b.get("frame"), len(b["atk"]), len(b["hurt"]))
    return "%s | %s | s2o=%s(%s) o2s=%s(%s)" % (
        one("我", r["self"]), one("敌", r["opp"]),
        r["hit"]["s2o"], ("%.2f" % r["gap"]["s2o"]) if r["gap"]["s2o"] is not None else "-",
        r["hit"]["o2s"], ("%.2f" % r["gap"]["o2s"]) if r["gap"]["o2s"] is not None else "-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--sec", type=float, default=3.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verify", type=int, default=0, metavar="N")
    a = ap.parse_args()

    try:
        st = A.ensure(verbose=True)
    except A.NotInBattle as e:
        print("[hit] 未进战斗：%s" % e)
        return 1

    if a.verify:
        verify(a.verify)
        return 0

    if a.json:
        print(json.dumps(read(st), ensure_ascii=False, indent=1, default=str))
        return 0

    n = max(1, int(a.hz * a.sec))
    dt = 1.0 / a.hz
    cc = {}
    prev = None
    t0 = time.time()
    for i in range(n):
        r = read(st, clips_cache=cc)
        line = brief(r)
        if line != prev:
            print("[%2d] %s" % (i, line), flush=True)
            prev = line
        time.sleep(dt)
    el = time.time() - t0
    print("\n%d 拍 / %.2f s = %.1f Hz" % (n, el, n / el))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
