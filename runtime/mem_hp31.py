"""mem_hp31 —— 窄区间找自机血量（假设自机满血 = 3145785）

mem_hp26 的宽区间 [500000,3300000] 撞上了 MAX_CAND=3000000 截断，
真正的字段很可能在被截断丢掉的那部分。这里把区间收窄到
「当前血条比例 × 3145785」的 ±3%，候选量会从 300 万降到几万，不再截断。
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

FULL = 3145785.0
RESET = (1024, 88)


def scam(lo, hi):
    return H.nrt("--i32", "--sample", "0.45", "--hz", "2",
                 "--range", "%d,%d" % (int(lo), int(hi)),
                 "--out", "/data/local/tmp/s31.bin")


def refine(lo, hi):
    return H.nrt("--i32", "--refine-rel", "/data/local/tmp/s31.bin",
                 "--rlo", "%.6f" % lo, "--rhi", "%.6f" % hi,
                 "--out", "/data/local/tmp/s31b.bin")


def addrs_of(out):
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def main():
    print("pid=%s" % H.pid())
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(2.0)
    print("复位 self=%.4f opp=%.4f" % (H.bar_self(), H.bar_opp()))

    print("[1] 打到 ~0.60")
    H.hurt_self(0.62, tries=10)
    H.enemy_attack(False)
    time.sleep(0.6)
    b0 = H.bar_self()
    print("  self=%.4f  预估 cur≈%.0f" % (b0, b0 * FULL))

    lo = int(b0 * FULL * 0.97)
    hi = int(b0 * FULL * 1.03)
    print("[2] 窄区间采样 [%d, %d]" % (lo, hi))
    out = scam(lo, hi)
    print(out[-500:])

    print("[3] 再打掉 ~0.15 后 refine")
    H.enemy_attack(True, wait=1.6)
    H.enemy_attack(False)
    time.sleep(0.5)
    b1 = H.bar_self()
    print("  self=%.4f  ratio=%.4f" % (b1, b1))
    out2 = refine(b1 * 0.98, b1 * 1.02)
    print(out2[-1200:])
    got = addrs_of(out2)
    print("  候选 %d 个" % len(got))

    if got:
        print("[4] watch 一行读回")
        print(H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in got[:20]),
                    "--rounds", "1")[-1200:])


if __name__ == "__main__":
    main()
