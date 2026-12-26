"""验证 hp_side.json 的 self/opp 有没有搞反 / 是否还指向当前这一局。

做法：复位回满血 → 记 (self,opp) → 打一套 → 再记。**掉的那个必须是对手**。
如果 self 掉了，说明两张表反了；如果都不掉，说明地址已经失效。

用法：cd runtime && py -u ../prog/verify_hp.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "runtime")))

import htable as HT          # noqa: E402
import nrtnet as NET         # noqa: E402


def pair(tag):
    pr = HT.read_pair()
    if not pr:
        print("%-12s 读失败" % tag)
        return None
    s, o, raw = pr
    print("%-12s self=%.4f (%d/%d)   opp=%.4f (%d/%d)"
          % (tag, s, raw[0], raw[1], o, raw[2], raw[3]))
    return (s, o)


def main():
    import relaunch as RL
    print("--- 复位回满血 ---")
    RL.tap(1024, 88)
    time.sleep(1.2)
    RL.tap(1024, 88)
    time.sleep(2.0)
    p0 = pair("T0 满血")

    print("--- 召唤敌人贴身 ---")
    try:
        import panel
        panel.summon_enemy()
    except Exception as e:
        print("  summon 失败:", e)
    time.sleep(2.4)
    pair("T1 召唤后")

    print("--- 打一套（skill1 → skill3 → 普攻）---")
    ac = NET.ActClient()
    for nm, aid in (("skill1", 10), ("skill3", 12), ("attack", 9)):
        ac.send("act1 %d" % aid)
        time.sleep(1.8)
        pair("  发 %-7s 后" % nm)
    ac.send("reset")
    ac.close()

    print("--- 等 2s ---")
    time.sleep(2.0)
    p1 = pair("T2 最终")

    if p0 and p1:
        ds, do = p0[0] - p1[0], p0[1] - p1[1]
        print("\n[结论] self 掉 %.4f   opp 掉 %.4f" % (ds, do))
        if do > 0.01 and ds < 0.005:
            print("  ✅ 表正确（只有对手掉血）")
        elif ds > 0.01 and do < 0.005:
            print("  ❌ 两张表反了（self/opp 需要交换）")
        elif ds < 0.005 and do < 0.005:
            print("  ⚠ 都没掉：地址可能失效，或这套招全空")
        else:
            print("  ⚠ 两边都掉：表可能指向同一对象，或我方真的挨打了")
    return 0


if __name__ == "__main__":
    sys.exit(main())
