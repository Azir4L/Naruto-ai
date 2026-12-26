"""mem_hp32 —— 修正比例口径后找我方血量

mem_hp31 的致命 bug：`--refine-rel` 的 `--rlo/--rhi` 是 **now/base**（相对采样时那一刻的值），
不是「现在的血条比例」。mem_hp25 之所以直接填 0.9071 能成，是因为它采样时 base 恰好等于满血。

这里改成 ratio = bar_now / bar_scan，并支持自己指定满血常数（默认 3145785）。
用法：py mem_hp32.py [FULL]
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

FULL = float(sys.argv[1]) if len(sys.argv) > 1 else 3145785.0
RESET = (1024, 88)


def addrs_of(out):
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def scan(lo, hi, out_file):
    return H.nrt("--i32", "--sample", "0.45", "--hz", "2",
                 "--range", "%d,%d" % (int(lo), int(hi)), "--out", out_file)


def refine(in_file, ratio, out_file, band=0.015):
    return H.nrt("--i32", "--refine-rel", in_file,
                 "--rlo", "%.6f" % (ratio * (1 - band)),
                 "--rhi", "%.6f" % (ratio * (1 + band)),
                 "--out", out_file)


def watch(addrs):
    out = H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in addrs), "--rounds", "1")
    m = re.search(r'"v":\[([^\]]+)\]', out)
    return [float(x) for x in m.group(1).split(",")] if m else []


def main():
    print("pid=%s  FULL=%.0f" % (H.pid(), FULL))
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(2.0)
    print("复位 self=%.4f" % H.bar_self())

    print("[1] 打到 ~0.60")
    H.hurt_self(0.62, tries=10)
    H.enemy_attack(False)
    time.sleep(0.6)
    b0 = H.bar_self()
    print("  采样点 self=%.4f → 预估 cur≈%.0f" % (b0, b0 * FULL))
    lo, hi = b0 * FULL * 0.97, b0 * FULL * 1.03

    cur = "/data/local/tmp/a.bin"
    nxt = "/data/local/tmp/b.bin"
    print("[2] 窄带采样 [%d, %d]" % (lo, hi))
    out = scan(lo, hi, cur)
    print(out[-400:])
    m = re.search(r"\[cand\]\s*(\d+)", out)
    if not m or int(m.group(1)) == 0:
        print("  区间内无候选 → FULL 假设可能错")
        return

    for rnd in range(5):
        print("[3.%d] 让我方再掉血" % rnd)
        H.enemy_attack(True, wait=1.3)
        H.enemy_attack(False)
        time.sleep(0.45)
        b1 = H.bar_self()
        if b1 < 0.03:
            print("  self 见底，停止"); break
        ratio = b1 / b0
        print("  self=%.4f  ratio=%.4f" % (b1, ratio))
        out2 = refine(cur, ratio, nxt)
        print("  " + [l for l in out2.splitlines() if "survived" in l][-1])
        got = addrs_of(out2)
        print("  候选 %d" % len(got))
        if not got:
            print("  全灭"); break
        cur, nxt = nxt, cur
        b0 = b0  # base 保持最初采样时刻
        if len(got) <= 40:
            print("  收窄到 %d 个，watch 复核：" % len(got))
            v = watch(got[:24])
            bar = H.bar_self()
            for a, x in zip(got[:24], v):
                print("    0x%x  %.0f  /FULL=%.4f   bar=%.4f  diff=%+.4f"
                      % (a, x, x / FULL, bar, x / FULL - bar))
            break


if __name__ == "__main__":
    main()
