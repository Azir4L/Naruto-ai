# -*- coding: utf-8 -*-
"""标签折叠（fold）的生产侧实现 —— 训练折叠 + 接管还原。

## 为什么要有这个文件

`docs/BC_SCORE_FORENSICS.md` 第十六章：v14 配对 A/B 里

    fold  Δ +0.0330 ± 0.0089（4/4 seed 为正，2σ = 0.0177）→ 显著更好

而同一批数据上 `obs50`（8 个派生态）Δ −0.0095 判无差别。
这是**唯一跨版本、跨样本量稳定正向**的改动，所以落进生产。

## 折叠的是什么

`17..21`（c1a/c1c2/c2a/c3c2/c3a）和 `25/26`（c1La/c3La）都是**同一个按键的派生**：
按普攻键之后往前推摇杆 / 长按，才会出这一类。它们的**前置条件极难观测**
（需要知道上一个技能是哪个、连段到第几下），所以网络要先学会「上一个技能是谁」
才能学「该出哪个变体」。折叠之后只需要学「该按普攻键了」，不必学「出哪一个」。

`22..24`（ult_a/ult_b/ult_c）是奥义键的三种变体，同理折叠到 `12`（skill3 位）。

**注意这是「压缩输出空间」，不是「合并同类标签」** —— 折叠后出招语义变了
（按 9 可能出 attack，也可能出 c1c2），所以**接管时必须还原**，
否则网络输出 9 就只会按普攻，把连段和长按全丢掉。

## 还原怎么选

折叠类内按 `dps_of(dist)` 选一个**射程够得着**的招：
- 折叠类 9（普攻组）：候选 `9/17/18/19/20/21/25/26`
- 折叠类 12（奥义组）：候选 `12/22/23/24`
- 其余类原样返回

射程用 `autoplay.REACH_CAP`（与决策层同一张表，避免两边打架）；
射程外只剩折叠类代表招时也返回它（总比不动强）。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# ★ 必须与 .tmp/cv_pool.py 的 FOLD 表逐位一致，否则离线 A/B 与生产不是同一件事。
FOLD = {a: a for a in range(27)}
for _a in (17, 18, 19, 20, 21, 25, 26):
    FOLD[_a] = 9
for _a in (22, 23, 24):
    FOLD[_a] = 12

# 折叠后的类别集合（升序）
FOLDED_CLASSES = sorted(set(FOLD.values()))

# 逆映射候选表
UNFOLD = {}
for _a in range(27):
    UNFOLD.setdefault(FOLD[_a], []).append(_a)

NAMES = {
    9: "attack",
    10: "skill1",
    11: "skill2",
    12: "skill3",
    13: "sub",
    14: "extra",
    15: "summon",
    16: "scroll",
    17: "c1a",
    18: "c1c2",
    19: "c2a",
    20: "c3c2",
    21: "c3a",
    22: "ult_a",
    23: "ult_b",
    24: "ult_c",
    25: "c1La",
    26: "c3La",
}


def fold(a):
    """真实动作 → 折叠类。"""
    return int(FOLD.get(int(a), int(a)))


def candidates(fa):
    """折叠类 → 所有可能的真实动作（含自身）。"""
    return list(UNFOLD.get(int(fa), [int(fa)]))


_R_CACHE = {}


def _reach(nm):
    """动作名 → 射程。先查 REACH_CAP（决策层现行表），缺失再查 range_cal 的 reliable。

    ★ 踩过的坑：只查 REACH_CAP 时，表里没有的招（c2a/sub/extra/ult_* 等）
      返回 0.0，而 `in_reach = (r <= 0.0) or ...` 把它当成「永远在射程内」，
      于是 5.0 身位时 `unfold(9)` 选了 reach 只有 1.20 的 c2a（实测打印
      `[fold] 折叠类 9 @5.00 → 19(c2a)`）。回退查 range_cal 才能拿到真值。
    """
    if nm in _R_CACHE:
        return _R_CACHE[nm]
    r = 0.0
    try:
        import autoplay as _A
        r = float(getattr(_A, "REACH_CAP", {}).get(nm, 0.0)) or 0.0
        if r <= 0.0:
            _rr = _A.load_ranges()
            r = float(_rr.get(nm, 0.0)) or 0.0
    except Exception:
        r = 0.0
    _R_CACHE[nm] = r
    return r


def _dps(nm, dist):
    try:
        import autoplay as _A
        import dps_table as _DT
        return float(_DT.rate(nm, dist, occ=max(_DT.OCCUPY.get(nm, 1.0), 0.7)))
    except Exception:
        return 0.0


def unfold(fa, dist=None, prefer=None):
    """折叠类 → 一个真实动作 id。

    参数
    ----
    fa : int        网络输出的折叠类
    dist : float    当前到对手的距离（用于射程过滤 + dps 排序）；None 时直接返回代表招
    prefer : dict   可选 {动作名: 额外权重}，用来把决策层的偏好（比如节奏闸门）带进来

    返回
    ----
    int   真实动作 id
    """
    fa = int(fa)
    cand = candidates(fa)
    if len(cand) == 1:
        return cand[0]
    if dist is None:
        # 没有距离信息时退化成代表招（折叠类自身），最保守
        return fa

    # ★ 先不管排序，先看有没有任何候选够得着。
    #   全部够不着时不能按 dps 选（dps 高的往往是最贴身的招），
    #   应该选射程最远的那个 —— 至少能往上贴。
    #   实测踩过：d=4.0/5.0 时按 dps 选出 c1c2（reach 1.50），
    #   等于让网络在 4 身位之外放一个 1.5 身位的招。
    reachable = []
    for a in cand:
        nm = NAMES.get(a)
        if nm is None:
            continue
        r = _reach(nm)
        if r <= 0.0 or float(dist) <= r + 0.05:
            reachable.append(a)
    if not reachable:
        best_a, best_r = fa, -1.0
        for a in cand:
            nm = NAMES.get(a)
            r = _reach(nm) if nm else 0.0
            if r > best_r:
                best_a, best_r = a, r
        return int(best_a)

    best, best_s = None, -1.0
    for a in reachable:
        nm = NAMES.get(a)
        if nm is None:
            continue
        s = _dps(nm, dist)
        if prefer:
            s *= float(prefer.get(nm, 1.0))
        # tie-break：更接近代表招的优先（稳定、可预期）
        s -= 1e-6 * abs(a - fa)
        if s > best_s:
            best, best_s = a, s
    return int(best if best is not None else fa)


def selfcheck():
    ok = True
    # 1) 折叠表覆盖 0..26
    for a in range(27):
        if a not in FOLD:
            print("[fold] 缺 %d" % a)
            ok = False
    # 2) 折叠类 = 17 个（0..16）
    if FOLDED_CLASSES != list(range(17)):
        print("[fold] 折叠类不是 0..16: %s" % (FOLDED_CLASSES[:5],))
        ok = False
    # 3) 逆映射往返
    for a in range(27):
        if a not in candidates(fold(a)):
            print("[fold] 往返失败 %d" % a)
            ok = False
    # 4) unfold 在射程内应优先选射程内的高 dps 招
    #    0.55 身位：c1c2（18，reach 1.50）应该赢过 attack（9，reach 3.00）？
    #    —— 实测 c1c2 0.5 带 rate 0.0754 > attack 0.0291，所以应该是 18
    u_near = unfold(9, dist=0.55)
    u_far = unfold(9, dist=5.00)
    print("[fold] 折叠类 9 @0.55 → %d(%s)   @5.00 → %d(%s)"
          % (u_near, NAMES.get(u_near), u_far, NAMES.get(u_far)))
    if u_near != 18:
        print("[fold] 警告：贴身没有选到 c1c2（可能 dps_table 变了）")
    u_ult = unfold(12, dist=1.0)
    print("[fold] 折叠类 12 @1.0 → %d(%s)" % (u_ult, NAMES.get(u_ult)))
    print("[fold] selfcheck %s" % ("OK" if ok else "FAILED"))
    return ok


if __name__ == "__main__":
    selfcheck()
