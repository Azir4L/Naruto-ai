"""mem_hp27 —— 用 pair 结构扫描找我方血量

对手血组布局已确认：(cur @A, max @A+8)，三份副本间隔 0xC0，max 恒 3105960。
自己那组必然同构。满血时 cur==max 无法用比例区分，所以先把自机打到 ~0.6，
再用 `--pair --stride 8 --ratio 0.55,0.65 --pair-max 2000000,4000000` 一次筛掉所有 1.0 附近的值。
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

RESET = (1024, 88)


def pair_scan(ratio_lo, ratio_hi, mlo, mhi):
    return H.nrt("--pair", "--stride", "8",
                 "--ratio", "%.4f,%.4f" % (ratio_lo, ratio_hi),
                 "--pair-max", "%d,%d" % (mlo, mhi),
                 "--sample", "0.3", "--hz", "2",
                 "--out", "/data/local/tmp/sp.bin")


def refine_pair(lo, hi, mlo, mhi):
    return H.nrt("--refine-pair", "/data/local/tmp/sp.bin", "--stride", "8",
                 "--rlo", "%.4f" % lo, "--rhi", "%.4f" % hi,
                 "--pair-max", "%d,%d" % (mlo, mhi),
                 "--out", "/data/local/tmp/sp2.bin")


def addrs_of(out):
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def main():
    print("pid=%d" % H.pid())
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(1.8)
    print("复位 self=%.4f opp=%.4f" % (H.bar_self(), H.bar_opp()))

    print("[1] 把自机打到 ~0.60")
    x = H.hurt_self(0.60, tries=10)
    time.sleep(0.8)
    x = H.bar_self()
    lo, hi = max(0.05, x - 0.05), min(0.98, x + 0.05)
    print("  伤后 self=%.4f  扫描比例带 [%.3f, %.3f]" % (x, lo, hi))

    print("[2] pair 结构扫描")
    out = pair_scan(lo, hi, 2000000, 4000000)
    print(out[-500:])
    n = re.search(r"\[pair\]\s*(\d+)\s*addresses", out)
    if not n or int(n.group(1)) == 0:
        print("  0 候选，终止")
        return

    print("[3] 再打掉一点，就地窄带 refine-pair")
    x2 = H.hurt_self(max(0.20, x - 0.18), tries=6)
    time.sleep(0.6)
    x2 = H.bar_self()
    r = x2
    print("  现在的 self=%.4f  ratio=%.4f" % (x2, r))
    out2 = refine_pair(r * 0.97, r * 1.03, 2000000, 4000000)
    print(out2[-900:])
    got = addrs_of(out2)
    print("  候选 %d" % len(got))

    if got:
        print("[4] watch 复核（值 / 最大值 应与血条同步）")
        print(H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in got[:12]),
                    "--rounds", "1")[-1000:])


if __name__ == "__main__":
    main()
