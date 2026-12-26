#!/usr/bin/env python
"""
orb_sub_test.py —— 把「受击释放替身」做成可靠动作（m10813 的修复验证）

旧流程的三个坑（全部已定位）
---------------------------
1. 「开敌人攻击 → 死等 2 秒 → 点一次替身」：替身只在**受击/浮空**窗口接受输入，
   点早了游戏直接丢弃。修法 = **连点**（50~60 ms 间隔持续点）。
2. `nrtnet.ActClient` 没有 `tap()` 方法，只有 `send(cmd)` —— 发 `"tap 4"`。
3. 自机血量已经 0 时替身完全无效 → 每轮先复位并确认 `hp_self > 0.5`。

实测（2026-11-03）：nrtact 连点 60 次 / 3 秒 → 奥义点 4→3 成功；adb tap 26 次同样成功。
所以「替身失效」不是注入问题，是**时序**问题 —— 必须在受伤窗口内连点。

用法：
    py orb_sub_test.py --rounds 5
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import panel as P
import relaunch as R
import nrtnet

SUB_BTN = 4          # nrtact 索引：4 = 替身 (1712,1275)
SPAM_GAP = 0.05
MAX_WAIT = 6.0
# 「真灭灯」= 某颗点掉到 0.00（实测）；受击闪白只会压到 0.26~0.29，绝不能当消耗。
DOT_DEAD = 0.05


def reset_full(min_hp=0.5, verbose=False):
    R.tap(*P.HUD_RESET)
    time.sleep(1.0)
    st = F.state()
    for _ in range(6):
        if st["hp_self"] > min_hp:
            return st
        time.sleep(0.3)
        st = F.state()
    if verbose:
        print("  复位失败 hp_self=%.3f" % st["hp_self"])
    return st


def sub_spam(act, max_wait=MAX_WAIT, gap=SPAM_GAP):
    """开敌人攻击 → 连点替身直到奥义点下降 → 关敌人攻击。
    返回 (是否成功, 用时秒, 点击次数)。"""
    n = 0
    got = False
    P.set_switch(P.SW_ENEMY_ATK, True)
    t0 = time.time()          # 计时必须放在 set_switch 之后：它内部两张 PNG 要 12 s，
    try:                      # 放在前面会让整个等待窗口提前耗尽（taps=0 的坑）
        while time.time() - t0 < max_wait:
            act.send("tap %d" % SUB_BTN)
            n += 1
            time.sleep(gap)
            if n % 2 == 0:                    # 每次查要 0.25s，隔 2 次
                d = F.state()["orbs_detail"]
                if any(v < DOT_DEAD for v in d):
                    got = True
                    break
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
    return got, round(time.time() - t0, 2), n


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=5)
    args = ap.parse_args()

    act = nrtnet.ActClient()
    ok = 0
    seen = 0
    try:
        for i in range(args.rounds):
            st = reset_full()
            if st["hp_self"] <= 0.5:
                print("#%d 复位后自机仍为 0，跳过" % i)
                continue
            seen += 1
            before = st["orbs"]
            got, dt, n = sub_spam(act)
            after = F.orbs()
            hp = F.state()["hp_self"]
            ok += 1 if got else 0
            print("#%d orbs %d -> %d  hp_self=%.2f  taps=%d  %s  (%.2fs)" % (
                i, before, after, hp, n, "OK" if got else "FAIL", dt), flush=True)
            time.sleep(0.3)
    finally:
        act.close()
    print("成功率 %d/%d（有效轮 %d）" % (ok, args.rounds, seen))


if __name__ == "__main__":
    main()
