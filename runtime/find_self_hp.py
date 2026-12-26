"""find_self_hp —— 通过「让敌人攻击我方」找出自己那组血量字段

对手的三组 (cur,max) 已定位：0x78937a6b5018/5020、50d8/50e0、50e8/50f0。
自己的一组必然也在同一张 Lua table 里，但满血时 cur==max，无法用「-8 处 != max」区分。
所以开「敌人攻击」让我方掉血，再观察哪一组跟着掉。
"""
import json
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402
import nrt_state as S  # noqa: E402

PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
ENEMY_ATK = (580, 286)


def gold(im, x, y, w=55, h=18):
    crop = im[y - h:y + h, x - w:x + w]
    if crop.size == 0:
        return 0.0
    b, g, r = crop[:, :, 0].astype(int), crop[:, :, 1].astype(int), crop[:, :, 2].astype(int)
    return float(((r > 150) & (g > 110) & (b < 120) & ((r - b) > 60)).mean())


def toggle_enemy_attack(on=True):
    R.tap(*PANEL_OPEN)
    time.sleep(1.2)
    g = gold(R.grab(), *ENEMY_ATK)
    print("  敌人攻击 金色占比=%.3f（>0.05 视为开启）" % g)
    is_on = g > 0.05
    if is_on != on:
        R.tap(*ENEMY_ATK)
        time.sleep(0.8)
        print("  已切换 ->", "开" if on else "关")
    R.tap(*PANEL_CLOSE)
    time.sleep(0.9)


def slots_show(addrs):
    vals = S.read_words(addrs)
    return [v - (1 << 32) if v > (1 << 31) else v for v in vals]


def main():
    base = 0x78937a6b5010
    # 同一张表里 +0x110..+0x180 之间所有槽位，两两看是否为 (cur,max) 对
    addrs = [base + 8 * i for i in range(0, 64)]
    print("== 开打前（自己满血，对手 %.2f）" % hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X))
    v0 = slots_show(addrs)
    for a, v in zip(addrs, v0):
        if 0 < v <= 3200000:
            print("  0x%x  %d" % (a, v))

    toggle_enemy_attack(True)
    print("== 等 8 秒让我方挨打")
    time.sleep(8)
    im = R.grab()
    print("  血条 self=%.4f opp=%.4f"
          % (hp_bar.red_ratio(im, *hp_bar.SELF_X), hp_bar.red_ratio(im, *hp_bar.OPP_X)))
    v1 = slots_show(addrs)
    print("== 变化项")
    for a, x, y in zip(addrs, v0, v1):
        if x != y:
            print("  0x%x  %d -> %d   (Δ=%+d)" % (a, x, y, y - x))

    toggle_enemy_attack(False)


if __name__ == "__main__":
    main()
