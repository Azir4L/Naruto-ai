"""面板「改变敌人位置」探针：确认它是否把敌人传送到我身边，并测技能是否命中。

用法：py summon_probe.py [次数]
"""
import sys
import time
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar
import nrt_ring
import relaunch as R

PANEL_OPEN = (72, 504)        # 左下「设置」
SUMMON = (1096, 496)          # 面板里「改变敌人位置」
PANEL_CLOSE = (1344, 392)     # 面板右侧 «
RESET = (1024, 88)
SKILL1 = (2064, 1264)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    R.tap(*RESET)
    time.sleep(2.0)
    print("复位后 opp=%.4f" % opp(), flush=True)
    for i in range(n):
        R.tap(*PANEL_OPEN)
        time.sleep(1.4)
        R.tap(*SUMMON)
        time.sleep(1.6)
        R.tap(*PANEL_CLOSE)
        time.sleep(1.2)
        im = R.grab()
        loc = nrt_ring.locate(im)
        before = hp_bar.red_ratio(im, *hp_bar.OPP_X)
        print("[%d] dist=%s self=%s opp=%s  hp_opp=%.4f"
              % (i, loc.get("dist"),
                 bool(loc.get("self_px")), bool(loc.get("opp_px")), before), flush=True)
        R.tap(*SKILL1)
        time.sleep(1.5)
        after = opp()
        print("     skill1: %.4f -> %.4f  dmg=%.4f" % (before, after, before - after), flush=True)
        if before - after > 0.02:
            print("     ★ 命中，说明敌人已在我身边", flush=True)


if __name__ == "__main__":
    main()
