"""verify_self —— 验证我方的血量候选是否与血条同步

候选来自 mem_hp26 的窄带 refine（base 全 3145785，像「最大血量」的兄弟字段）。
判据：让我方继续掉血，候选值必须同步下降，且 v/3145785 ≈ 血条比例。
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

CAND = [
    0x789380688614, 0x789380688630, 0x789380688660,
    0x789380688670, 0x7893806886e0, 0x789380688750,
]
FULL = 3145785.0
SKILL1 = (2064, 1264)


def watch(addrs):
    out = H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in addrs), "--rounds", "1")
    m = re.search(r'"v":\[([^\]]+)\]', out)
    if not m:
        return []
    return [float(x) for x in m.group(1).split(",")]


def main():
    print("pid=%d" % H.pid())
    for step in range(8):
        b = H.bar_self()
        v = watch(CAND)
        dots = "  ".join("%.4f" % (x / FULL) for x in v)
        diffs = "  ".join("%+.4f" % (x / FULL - b) for x in v)
        print("self=%.4f | %s | diff %s" % (b, dots, diffs))
        if b < 0.05:
            break
        # 让我方继续掉血：开敌人攻击一小会儿
        H.enemy_attack(True, wait=1.2)
        time.sleep(1.0)
    H.enemy_attack(False)
    print("done")


if __name__ == "__main__":
    main()
