"""节奏闸门单测 —— 按用户 m39404 / m39409 的两条规则重写。

覆盖的 6 个场景：
  1. 筹码全稳（压力低）                 → 想怎么打怎么打，不拦
  2. 对方替身将好 + 我领先 + 手上是小后摇 → 照打（用户：不该掉招）
  3. 对方替身将好 + 我领先 + 手上是大后摇 → **换**成一招小后摇的
  4. 对方替身将好 + 我落后（被拿先手）   → **停手**，拉开替身差
  5. 对方替身将好 + 我落后 + 手上正好小后摇 → 打完就走（不算露破绽）
  6. 对方替身将好 + 我领先 + 只有大后摇招 → 停手（唯一该走位的情况）

前 4 个是纯函数测试（快、确定性），最后 2 个走 Expert 集成。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import rhythm as RH


def show(title, got, want):
    ok = "OK " if got == want else "FAIL"
    print("  [%s] %-46s got=%s want=%s" % (ok, title, got, want))
    return got == want


def test_pure():
    print("=== 纯函数：gate_decision ===")
    n_ok = 0
    total = 0

    # 1. 压力低 → 一律 GO（不管后摇大小、不管替身差）
    d, p = RH.gate_decision("skill2", ["skill2", "attack"], None, None, 0.0, 0.10)
    total += 1; n_ok += show("压力低 → GO", (d, p), ("go", "skill2"))

    # 2. 压力高 + 我领先（opp 比我早替） + 手上小后摇 → GO
    #    my_sub=10（我 10s 才替，还有 5s），opp_sub=0（对方 0s 替，已好）
    #    my_left = 15-5 = 10, opp_left = 15-15 = 0 → diff = +10 > 0 = 我落后
    #    所以「我领先」要 opp_left > my_left，即对方刚替完(opp_sub 很近)、我更早替
    d, p = RH.gate_decision("attack", ["attack", "skill2"], 0.0, 10.0, 12.0, 0.90)
    total += 1; n_ok += show("压力高 + 我领先 + 小后摇 → GO", (d, p), ("go", "attack"))

    # 3. 压力高 + 我领先 + 大后摇 → SWAP 到小后摇
    d, p = RH.gate_decision("skill2", ["skill2", "c3a", "attack"], 0.0, 10.0, 12.0, 0.90)
    total += 1; n_ok += show("压力高 + 我领先 + 大后摇 → SWAP", (d, p), ("swap", "attack"))
    #    注意：c3a 与 attack 后摇 5 / 3，挑最小 → attack；同后摇时按名字长度

    # 4. 压力高 + 我落后 + 大后摇 → DISENGAGE
    #    my_sub=10（10s 前替，还有 5s），opp_sub=0（15s 前替，已好）→ diff = +5
    d, p = RH.gate_decision("skill2", ["skill2", "attack"], 10.0, 0.0, 15.0, 0.90)
    total += 1; n_ok += show("压力高 + 我落后 + 大后摇 → DISENGAGE", (d, p), ("disengage", None))

    # 5. 压力高 + 我落后 + 手上正好小后摇 → GO（打完立刻能走）
    d, p = RH.gate_decision("attack", ["attack", "skill2"], 10.0, 0.0, 15.0, 0.90)
    total += 1; n_ok += show("压力高 + 我落后 + 小后摇 → GO", (d, p), ("go", "attack"))

    # 6. 压力高 + 我领先 + 只有大后摇 → DISENGAGE（唯一该走位的情况）
    #    注意 skill1 后摇也是 5（小后摇），所以候选取 skill2(9) / c1c2(6) 这两个大的
    d, p = RH.gate_decision("skill2", ["skill2", "c1c2"], 0.0, 10.0, 12.0, 0.90)
    total += 1; n_ok += show("压力高 + 我领先 + 无小后摇 → DISENGAGE", (d, p), ("disengage", None))

    # 附：后摇分级自检
    total += 1; n_ok += show("attack 小后摇", RH.is_low_recovery("attack"), True)
    total += 1; n_ok += show("c3a 小后摇（用户点名）", RH.is_low_recovery("c3a"), True)
    total += 1; n_ok += show("skill2 不是小后摇", RH.is_low_recovery("skill2"), False)
    total += 1; n_ok += show("ult_b 不是小后摇", RH.is_low_recovery("ult_b"), False)
    total += 1; n_ok += show("未知招按 8 拍", RH.recovery_of("nonexistent"), 8)

    # sub_diff 符号（my_sub=10 / opp_sub=0 / now=15 / cd=15）
    #   my_left = 15-(15-10) = 10，opp_left = 15-(15-0) = 0 → +10 = 我落后
    total += 1; n_ok += show("sub_diff 我落后 = 正", round(RH.sub_diff(10.0, 0.0, 15.0), 3), 10.0)
    #   my_sub=0 / opp_sub=10 / now=12：my_left=3，opp_left=13 → -10 = 我领先
    total += 1; n_ok += show("sub_diff 我领先 = 负", round(RH.sub_diff(0.0, 10.0, 12.0), 3), -10.0)
    total += 1; n_ok += show("sub_diff 未知 = 0", RH.sub_diff(None, 0.0, 12.0), 0.0)

    print("=== 纯函数 %d/%d ===" % (n_ok, total))
    return n_ok, total


def test_expert():
    """集成：闸门开关对 Expert.act_once 的影响。

    ★ 训练场里 `_opp_sub_t` 恒 None（木桩不替身）→ `opp_sub_pressure` 返 0.5，
      低于 hold=0.70 → **闸门在训练场永远是 no-op**。所以规则 1/2 的分派
      必须手工构造高压力才能验到（见用例 7 / 8）。
    """
    print("=== 集成：Expert.act_once ===")
    import autoplay as AP
    n_ok = 0
    total = 0

    total += 1
    n_ok += show("默认 RHYTHM_GATE 关闭", AP.RHYTHM_GATE, False)

    try:
        import nrtnet
        act = nrtnet.ActClient()
    except Exception as e:
        print("  [SKIP] 连不上 nrtact（%s），只跑纯函数" % e)
        return n_ok, total

    try:
        import collections
        now0 = 5000.0
        st = {"dist": 1.2, "orbs": 4, "hp_s": 1.0, "hp_o": 1.0,
              "self": [0.0, -2.0, -2.0], "opp": [1.2, -2.0, -2.0]}

        def fresh():
            ex = AP.Expert(act, inject=False)
            ex.R = AP.load_ranges()
            ex.last = collections.defaultdict(lambda: -1e9)
            return ex

        # 1) 压力 0（训练场真实情形）→ 闸门不拦
        for gate in (False, True):
            AP.RHYTHM_GATE = gate
            ex = fresh()
            picks = []
            now = now0
            for _ in range(3):
                idx, nm = ex.act_once(st, now)
                picks.append(nm)
                now += 0.1
                if not nm.startswith("move_"):
                    break
            print("    gate=%-5s picks=%s" % (gate, picks))
            if gate:
                total += 1
                n_ok += show("压力 0 时不拦", not all(p.startswith("move_")
                                                    for p in picks), True)

        # 2) 规则 1：我领先 + 对方替身将好 + 手上是大后摇 → 必须换招
        #    opp_sub 在 now-12（对方 3s 后就好 → pressure = 1-3/15 = 0.80 高）
        #    my_sub  在 now-14.5（我 0.5s 后就好）
        #    → sub_diff = 0.5 - 3 = -2.5 < 0 = 我领先
        AP.RHYTHM_GATE = True
        ex = fresh()
        ex._opp_sub_t = now0 - 12.0
        ex._opp_orbs = 4
        ex.last["sub"] = now0 - 14.5
        ex.pick_skill = lambda s, t: "skill2"
        ex.skill_cands = lambda s, t: ["skill2", "attack", "c3a"]
        idx, nm = ex.act_once(st, now0)
        total += 1
        n_ok += show("规则1 我领先+大后摇 → 换招", nm in ("attack", "c3a"), True)
        print("      (%s) gate_swap=%d" % (nm, ex._gate_swap))
        total += 1
        n_ok += show("  换招计数 +1", ex._gate_swap, 1)

        # 3) 规则 2：我落后 + 对方替身将好 → 必须停手走位
        #    opp_sub 在 now-14（对方 1s 后就好 → pressure 0.933）
        #    my_sub  刚替（now，我 15s 后才好）→ diff = 15-1 = +14 = 我落后
        ex = fresh()
        ex._opp_sub_t = now0 - 14.0
        ex._opp_orbs = 4
        ex.last["sub"] = now0
        ex.pick_skill = lambda s, t: "skill2"
        ex.skill_cands = lambda s, t: ["skill2", "attack", "c3a"]
        idx, nm = ex.act_once(st, now0)
        total += 1
        n_ok += show("规则2 我落后 → 停手走位", nm.startswith("move_"), True)
        print("      (%s) gate_block=%d" % (nm, ex._gate_block))
        total += 1
        n_ok += show("  停手计数 +1", ex._gate_block, 1)

        # 4) 规则 2 的例外：我落后但手上正好是小后摇 → 照打
        #    （attack 是白给，不用转身；连调 2 拍防「先转向」分支）
        ex = fresh()
        ex._opp_sub_t = now0 - 14.0
        ex._opp_orbs = 4
        ex.last["sub"] = now0
        ex.pick_skill = lambda s, t: "attack"
        ex.skill_cands = lambda s, t: ["attack", "skill2"]
        picks = []
        now = now0
        for _ in range(2):
            idx, nm = ex.act_once(st, now)
            picks.append(nm)
            now += 0.1
            if not nm.startswith("move_"):
                break
        total += 1
        n_ok += show("规则2 例外 小后摇 → 照打", picks[-1] == "attack", True)
        print("      picks=%s" % picks)

    finally:
        try:
            act.close()
        except Exception:
            pass
        AP.RHYTHM_GATE = False

    print("=== 集成 %d/%d ===" % (n_ok, total))
    return n_ok, total


if __name__ == "__main__":
    a, b = test_pure()
    c, d = test_expert()
    print("\n总计 %d/%d" % (a + c, b + d))
    sys.exit(0 if (a + c) == (b + d) else 1)
