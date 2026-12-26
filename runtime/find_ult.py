"""找出「自己」的奥义按钮：网格点击 + 奥义点读数

奥义点 = 左上角 4 颗紫色菱形（`orbs_hud.py`，已标定）。
放奥义会清空奥义点，所以只要点某个位置后 self 4→0，那个位置就是奥义按钮。

    py find_ult.py            网格扫右下按钮区
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import orbs_hud as O
import panel as P
import relaunch as R


def self_orbs():
    return O.read(O.grab(), "self")[0]


def main():
    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)

    pts = []
    for y in range(860, 1400, 60):
        for x in range(1900, 2500, 60):
            pts.append((x, y))
    # 左下孤立圆
    for x in range(1660, 1820, 40):
        for y in range(1220, 1360, 40):
            pts.append((x, y))

    print("候选点 %d 个" % len(pts))
    for x, y in pts:
        R.tap(*P.HUD_RESET)
        time.sleep(1.15)
        before = self_orbs()
        if before < 4:
            print("  复位没回满（%d），跳过 (%d,%d)" % (before, x, y))
            continue
        R.tap(x, y)
        time.sleep(1.6)
        after = self_orbs()
        if after < before:
            print("  ★ (%d,%d)  奥义点 %d → %d" % (x, y, before, after))
        elif after > before:
            print("  ? (%d,%d)  %d → %d" % (x, y, before, after))


if __name__ == "__main__":
    main()
