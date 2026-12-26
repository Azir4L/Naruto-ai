"""验证 self_t / opp_t 两个地址到底跟谁：连读 + 走位 + 召唤，看谁动。

用法：cd runtime && py -u ../prog/verify_addr.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "runtime")))

import tf_dd as DD           # noqa: E402
import nrtnet as NET         # noqa: E402
import nrt_state as S        # noqa: E402


def show(tag):
    r = DD.read()
    s, o = r.get("self"), r.get("opp")
    print("%-14s self=%s  opp=%s" % (tag, s, o))
    return s, o


def walk(ac, d, sec):
    ac.send("reset")
    ac.send("move %d" % d)
    time.sleep(sec)
    ac.send("move 8")
    time.sleep(0.4)
    ac.send("reset")


def main():
    ac = NET.ActClient()
    show("T0 idle")
    time.sleep(1.0)
    show("T1 idle+1s")

    print("--- 走 E 2.0s ---")
    walk(ac, 2, 2.0)
    time.sleep(0.4)
    show("T2 after E")

    print("--- 走 W 2.0s ---")
    walk(ac, 6, 2.0)
    time.sleep(0.4)
    show("T3 after W")

    print("--- 召唤敌人（瞬移到身上）---")
    try:
        import panel
        panel.summon_enemy()
    except Exception as e:
        print("  summon 失败:", e)
    time.sleep(2.4)
    show("T4 after summon")

    print("--- 敌人攻击 6s（AI 会跑位）---")
    try:
        import panel
        panel.set_switch(panel.SW_ENEMY_ATK, True)
        for i in range(6):
            time.sleep(1.0)
            show("  T5+%ds" % (i + 1))
        panel.set_switch(panel.SW_ENEMY_ATK, False)
    except Exception as e:
        print("  enemy atk 失败:", e)

    print("--- 复位 ---")
    try:
        import relaunch as RL
        RL.tap(1024, 88)
        time.sleep(1.2)
        RL.tap(1024, 88)
        time.sleep(1.5)
    except Exception as e:
        print("  reset 失败:", e)
    show("T6 reset")

    ac.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
