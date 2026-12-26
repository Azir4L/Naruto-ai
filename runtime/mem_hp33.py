"""mem_hp33 —— 找自机血量：pair 结构扫描 + 正确的两次 bar 比例 refine-pair

mem_hp27 失败的原因不是判据错，而是第二次 hurt 把自机打到 0（bar=0.0000），
refine 拿到 ratio=0 自然全灭。这里改成小步 hurt（每次只开 0.6s 敌人攻击并立即关），
每步后读血条，精确停在目标比例上，再用 bar2/bar1 做 refine。
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

RESET = (1024, 88)
BIN = "/data/local/tmp/sp33.bin"
BIN2 = "/data/local/tmp/sp33b.bin"


def nudge(target, step=0.7, maxsteps=30):
    """小步让自机掉血到 target 附近。"""
    for i in range(maxsteps):
        b = H.bar_self()
        if b <= target:
            return b
        H.enemy_attack(True, wait=step)
        H.enemy_attack(False)
        time.sleep(0.25)
    return H.bar_self()


def addrs_of(out):
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def main():
    print("pid=%s" % H.pid())
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(2.0)
    print("复位 self=%.4f" % H.bar_self())

    print("[1] 小步打到 0.58")
    b1 = nudge(0.58)
    print("  b1=%.4f" % b1)
    if b1 < 0.15:
        print("  掉太快，重来"); return

    lo, hi = max(0.05, b1 - 0.06), min(0.99, b1 + 0.06)
    print("[2] pair 扫描 ratio=[%.3f, %.3f] stride=8" % (lo, hi))
    out = H.nrt("--pair", "--stride", "8",
                "--ratio", "%.4f,%.4f" % (lo, hi),
                "--pair-max", "1500000,4000000",
                "--sample", "0.3", "--hz", "2", "--out", BIN)
    print(out[-450:])
    m = re.search(r"\[pair\]\s*(\d+)\s*addresses", out)
    if not m or int(m.group(1)) == 0:
        print("  0 候选，终止"); return

    print("[3] 小步打到 0.33")
    b2 = nudge(0.33)
    print("  b2=%.4f" % b2)
    if b2 < 0.05:
        print("  掉太快，终止"); return

    ratio = b2 / b1
    print("[4] refine-pair ratio=%.4f (%.4f/%.4f)" % (ratio, b2, b1))
    out2 = H.nrt("--refine-pair", BIN, "--stride", "8",
                 "--rlo", "%.6f" % (ratio * 0.97),
                 "--rhi", "%.6f" % (ratio * 1.03),
                 "--pair-max", "1500000,4000000", "--out", BIN2)
    print(out2[-900:])
    got = addrs_of(out2)
    print("  候选 %d 个" % len(got))

    if not got:
        print("  全灭 —— 自机血量可能不是 stride=8 的 (cur,max) 相邻结构")
        return

    print("[5] watch 复核（v/max 应 ≈ 血条）")
    inter = []
    for a in got[:14]:
        inter += [a, a + 8]
    out3 = H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in inter), "--rounds", "1")
    print(out3[-1400:])
    m = re.search(r'"v":\[([^\]]+)\]', out3)
    if m:
        v = [float(x) for x in m.group(1).split(",")]
        bar = H.bar_self()
        print("  当前血条 self=%.4f" % bar)
        for i in range(0, len(v) - 1, 2):
            cur, mx = v[i], v[i + 1]
            if mx > 0:
                print("    0x%x  cur=%.0f max=%.0f ratio=%.4f diff=%+.4f"
                      % (got[i // 2], cur, mx, cur / mx, cur / mx - bar))


if __name__ == "__main__":
    main()
