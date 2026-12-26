# -*- coding: utf-8 -*-
"""obs_sub —— 子技能/派生技观测 8 维（接在 obs35 后面：35 -> 43）

★ 为什么要这 8 维、而不是「给 sub2 加一个就绪位」
  实测 11 局 18,613 拍（.cap/live/live-*.jsonl）：
    - cds.sub2（我方子技能 CD）在全部 18,613 拍里 total 恒 0、ready 恒 True，
      单局内 0 次翻转 —— 只加「sub2 就绪位」等于往数据集里加一列常量；
    - 对手侧只有 live-223020 一局出现过 cdo.sub2 total=300（558 拍）。
  也就是说这游戏的「子技能」在本批忍者上**不走独立 CD 槽**，它是
  二技能解锁后的派生动作（aid=47）。所以真正有判别力的不是 sub2 的
  就绪位，而是**派生技的可用窗口**：二技能是否正在 CD + 手上有没有奥义点。

★ 8 维的定义（每侧 4 维，我方 s_ / 对手 o_）
  1. *_sub2_rdy   子技能槽就绪位（0/1）。留它是为了将来遇到真有独立
                  CD 的忍者时不必再改契约 —— 现在它绝大多数时候是常数 1。
  2. *_sk2_cool   二技能是否在 CD（total>0 且 not ready）→ 0/1。活性最高：
                  我方 0.246 / 对手 0.447 非零率，每局 13.3 / 19.6 次翻转。
  3. *_sk2_el     二技能 CD 已走完的比例 (total-left)/total ∈ [0,1]，不在
                  CD 时写 0。给网络一个「还差多久能接派生」的连续量。
  4. *_sub_win    派生窗口 = sk2_cool 且 奥义点 >= 1 → 0/1。实测 0.232 /
                  0.406 非零率，与 sk2_cool 同量级但语义是「现在能接」。

★ 防泄漏口径（与 scripts/live_to_npz.py 的 obs24_at 一致）
  CD 类字段一律取 i-1 拍：决策发生在 i 拍，但「技能还剩多久」是 i 拍
  才读到的事后值。用 bits_at(rows, i) 会自动取 i-1 拍。

★ 活性判据（skills/naruto-ai-obs-contract-repair 的纪律）
  8 维组合在 18,613 拍上有 8,031 个唯一行（43.1%），全 0 的拍只占 4.2%。
  低于 5% 唯一行率的维度块不许进数据集。
"""

import obs_contract as OC

SUB_DIM = 8
SUB_NAMES = (
    "s_sub2_rdy", "s_sk2_cool", "s_sk2_el", "s_sub_win",
    "o_sub2_rdy", "o_sk2_cool", "o_sk2_el", "o_sub_win",
)

# 派生技的父技能；本批语料里子技能没有独立 CD，门控在父技能上
PARENT_SLOT = "skill2"
SUB_SLOT = "sub2"


def _slot(d, nm):
    """把 {"sub2": [left, total, ready]} 或 {"sub2": {...}} 解析成 (left,total,ready)。

    返回 None 表示「这一槽不存在 / 读不到」——与 obs_opp 同一条规则，
    调用方把它当 0.0 处理。
    """
    if not d:
        return None
    v = d.get(nm)
    if isinstance(v, (list, tuple)):
        if len(v) < 2:
            return None
        try:
            left = float(v[0] or 0.0)
            total = float(v[1] or 0.0)
        except (TypeError, ValueError):
            return None
        ready = bool(v[2]) if len(v) >= 3 else (left <= 0.0)
        return left, total, ready
    if isinstance(v, dict):
        try:
            left = float(v.get("left") or 0.0)
            total = float(v.get("total") or 0.0)
        except (TypeError, ValueError):
            return None
        ready = v.get("ready")
        if ready is None:
            ready = left <= 0.0
        return left, total, bool(ready)
    return None


def _orbit(r, side):
    """奥义点：日志 orb 是 [self, opp]；缺失返回 None。"""
    o = r.get("orb")
    if isinstance(o, (list, tuple)) and len(o) >= 2:
        try:
            return float(o[0] if side == "s" else o[1])
        except (TypeError, ValueError):
            return None
    return None


def _one_side(r, side):
    """一侧 4 维：[sub2_rdy, sk2_cool, sk2_el, sub_win]"""
    cd = r.get("cds") if side == "s" else r.get("cdo")
    sub = _slot(cd, SUB_SLOT)
    par = _slot(cd, PARENT_SLOT)

    sub_rdy = 1.0 if (sub is not None and sub[2]) else 0.0

    cool = 0.0
    el = 0.0
    if par is not None:
        left, total, ready = par
        if total > 0.0 and not ready:
            cool = 1.0
            el = (total - left) / total
            if el < 0.0:
                el = 0.0
            elif el > 1.0:
                el = 1.0

    orb = _orbit(r, side)
    win = 1.0 if (cool > 0.0 and orb is not None and orb >= 1.0) else 0.0
    return [sub_rdy, cool, el, win]


def bits_of_row(r):
    """从一行日志现算子技能 8 维（不碰内存、不需要采集器改动）。

    防泄漏：调用方应传 i-1 拍的行进来（或用 bits_at）。
    """
    return _one_side(r, "s") + _one_side(r, "o")


def has_cd(r):
    """这一行日志有没有 CD 快照（teach-*.jsonl 没有 cds/cdo，live-*.jsonl 有）。"""
    return bool(r) and (bool(r.get("cds")) or bool(r.get("cdo")))


def bits_at(rows, i):
    """取第 i 拍决策用的 8 维：CD 与奥义点用 i-1 拍（i=0 退化为用自己）。

    ★ 缺 CD 快照时返回 8 个 0，**不返回空列表** —— 与 obs_opp 的
    「None 一律写 0.0」同一条规则。历史教训：让调用方「缺就跳过」会把
    teach 语料（没有 cds 字段）整批丢光，而 8 个 0 只是常量列，至少不毁样本。
    """
    if not rows:
        return [0.0] * SUB_DIM
    j = i - 1 if i > 0 else i
    if j < 0 or j >= len(rows):
        return [0.0] * SUB_DIM
    return bits_of_row(rows[j])


EXT_DIM_SUB = OC.EXT_DIM_SUB_READY + SUB_DIM  # 35 + 8 = 43


def col_of_rows(rows):
    """整局一次算出 8 维序列（长度 = len(rows)），每项都是 list[8]。

    内部用 bits_at 的口径（CD/奥义点取 i-1 拍），所以直接拿去和
    rows 逐行对齐即可，不要再自己错位。
    """
    return [bits_at(rows, i) for i in range(len(rows))]


def to43(obs, bits=None):
    """把 obs（24/34/35 任一）补到 43 维：原维在前，子技能 8 维在尾。

    obs 短于 35 时按 0 补齐（与 obs_opp.to44 同一条规则）。
    """
    if obs is None:
        return None
    a = list(obs)
    if len(a) > OC.EXT_DIM_SUB_READY:
        a = a[:OC.EXT_DIM_SUB_READY]
    while len(a) < OC.EXT_DIM_SUB_READY:
        a.append(0.0)
    b = bits if bits is not None else [0.0] * SUB_DIM
    if len(b) != SUB_DIM:
        raise ValueError("bits 长度必须 %d，收到 %d" % (SUB_DIM, len(b)))
    return [float(x) for x in a] + [float(x) for x in b]


def names43():
    """43 维的完整名字表（前 35 维沿用 obs_contract 的口径，尾 8 维用 SUB_NAMES）。"""
    base = None
    for fn in ("names35", "names34", "names"):
        f = getattr(OC, fn, None)
        if f is not None:
            try:
                base = list(f())
                break
            except Exception:
                pass
    if not base or len(base) < OC.EXT_DIM_SUB_READY:
        base = ["v%d" % i for i in range(OC.EXT_DIM_SUB_READY)]
    return base[:OC.EXT_DIM_SUB_READY] + list(SUB_NAMES)


def check43(v, tol=1e-6):
    """校验 43 维：维度对、全有限、6 个 0/1 位不能是小数。"""
    if v is None:
        return False, "None"
    if len(v) != EXT_DIM_SUB:
        return False, "维度 %d != %d" % (len(v), EXT_DIM_SUB)
    for i, x in enumerate(v):
        try:
            f = float(x)
        except (TypeError, ValueError):
            return False, "第 %d 维不是数：%r" % (i, x)
        if f != f or f in (float("inf"), float("-inf")):
            return False, "第 %d 维非有限：%r" % (i, x)
    for k in (0, 1, 3, 4, 5, 7):
        x = float(v[OC.EXT_DIM_SUB_READY + k])
        if abs(x) > tol and abs(x - 1.0) > tol:
            return False, "第 %d 维应为 0/1，实为 %r" % (OC.EXT_DIM_SUB_READY + k, x)
    return True, "ok"


def describe():
    lines = ["obs_sub：子技能/派生技 %d 维（接在 obs35 之后，35 -> %d）"
             % (SUB_DIM, EXT_DIM_SUB)]
    for i, nm in enumerate(SUB_NAMES):
        lines.append("  [%2d] %s" % (OC.EXT_DIM_SUB_READY + i, nm))
    lines.append("  判据：8 维组合唯一行率 > 5%（实测 43.1%），全 0 拍占比 < 20%（实测 4.2%）")
    return "\n".join(lines)


if __name__ == "__main__":
    print(describe())
    demo = {"cds": {"skill2": [30, 360, False], "sub2": [0, 0, True]},
            "cdo": {"skill2": [0, 300, True], "sub2": [0, 0, True]},
            "orb": [2, 3]}
    b = bits_of_row(demo)
    print("demo bits =", b)
    v = to43([0.0] * OC.EXT_DIM_SUB_READY, b)
    print("to43 len =", len(v), "check =", check43(v))
