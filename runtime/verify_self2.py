"""verify_self2 —— 敌方持续攻击期间，同步观察我方血条与两个 max==3145785 的候选

判据：值必须随血条同步下降，且 v/3145785 ≈ bar。
用中点消除「读血条」与「读内存」之间的采样延迟。
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mem_hp26 as H  # noqa: E402

CAND = [0x7893b2838e08, 0x7893b283e180]
FULL = {0x7893b2838e08: 3145786.0, 0x7893b283e180: 3145785.0}
RESET = (1024, 88)


def watch(addrs):
    out = H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in addrs), "--rounds", "1")
    m = re.search(r'"v":\[([^\]]+)\]', out)
    return [float(x) for x in m.group(1).split(",")] if m else []


def main():
    print("pid=%d" % H.pid())
    H.nrt("--probe")
    H.R.tap(*RESET)
    time.sleep(1.8)
    print("复位后 self=%.4f" % H.bar_self())

    H.enemy_attack(True)
    print("敌人攻击已开，开始同步观察")
    rows = []
    for i in range(16):
        b0 = H.bar_self()
        v = watch(CAND)
        b1 = H.bar_self()
        mid = (b0 + b1) / 2
        r = [x / FULL[a] for a, x in zip(CAND, v)]
        print("%2d  bar %.4f->%.4f  mid=%.4f  | %.4f (%+.4f) | %.4f (%+.4f)"
              % (i, b0, b1, mid, r[0], r[0] - mid, r[1], r[1] - mid))
        rows.append((mid, r))
        if b1 < 0.03:
            print("  self 见底，停止")
            break
        time.sleep(0.4)

    H.enemy_attack(False)
    print("\n汇总（与血条的相关性应接近 1.0）")
    import statistics
    bars = [m for m, _ in rows]
    for k, a in enumerate(CAND):
        vals = [r[k] for _, r in rows]
        try:
            mb = statistics.mean(bars)
            mv = statistics.mean(vals)
            cov = sum((b - mb) * (v - mv) for b, v in zip(bars, vals))
            vb = sum((b - mb) ** 2 for b in bars)
            vv = sum((v - mv) ** 2 for v in vals)
            corr = cov / ((vb * vv) ** 0.5) if vb and vv else 0.0
        except Exception:
            corr = 0.0
        print("  0x%x  corr=%+.4f  mean_diff=%+.4f" % (a, corr, statistics.mean(
            [v - b for b, v in zip(bars, vals)])))


if __name__ == "__main__":
    main()
