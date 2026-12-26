"""mem_hp34 —— 严格复刻 mem_hp25（成功套路），只是把「掉血者」换成我方

mem_hp25 正确的地方（mem_hp26/31/32/33 都踩错的）：
  ratio 必须 = bar_now / bar_sampled，而不是 bar_now 的绝对值。
  只有「采样点恰好满血」时两者才相等。

流程：
  1) 复位到满血，读 bar_base（≈0.9978）
  2) 宽区间 int32 采样（500000..3300000，MAX_CAND 会截断，无妨）
  3) 小步开「敌人攻击」让我方掉到 ~0.80，读 bar_now
  4) refine-rel，ratio = bar_now / bar_base，带宽 ±3%
  5) 反复 3)~4) 收窄；候选 ≤32 时 watch 复核并与血条比对
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

RESET = (1024, 88)
A = "/data/local/tmp/s34a.bin"
B = "/data/local/tmp/s34b.bin"


def addrs_of(out):
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def killed(out):
    m = re.search(r"->\s*(\d+)\s*survived", out)
    return int(m.group(1)) if m else -1


def main():
    print("pid=%s" % H.pid())
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(2.2)
    base = H.bar_self()
    print("采样点 self=%.4f（当作 base）" % base)

    print("[1] 宽区间采样")
    out = H.nrt("--i32", "--sample", "0.45", "--hz", "2",
                "--range", "500000,3300000", "--out", A)
    print(out[-350:])
    if not re.search(r"\[cand\]\s*\d+", out):
        print("  采样失败"); return

    cur, nxt = A, B
    total = -1
    for rnd in range(6):
        print("[%d] 小步掉血" % (rnd + 2))
        for _ in range(6):
            H.enemy_attack(True, wait=0.7)
            H.enemy_attack(False)
            time.sleep(0.25)
            b = H.bar_self()
            if b < base * 0.94:
                break
        b = H.bar_self()
        if b < 0.05:
            print("  self 见底，停止"); break
        ratio = b / base
        print("  self=%.4f  ratio=%.4f  带宽 [%.4f, %.4f]"
              % (b, ratio, ratio * 0.97, ratio * 1.03))
        out2 = H.nrt("--i32", "--refine-rel", cur,
                     "--rlo", "%.6f" % (ratio * 0.97),
                     "--rhi", "%.6f" % (ratio * 1.03), "--out", nxt)
        total = killed(out2)
        print("  survived=%d" % total)
        if total <= 0:
            print("  全灭"); break
        got = addrs_of(out2)
        cur, nxt = nxt, cur
        if 0 < total <= 32:
            print("[watch] %d 个候选：" % len(got))
            out3 = H.nrt("--i32", "--watch", ",".join("0x%x" % a for a in got),
                         "--rounds", "1")
            m = re.search(r'"v":\[([^\]]+)\]', out3)
            if m:
                v = [float(x) for x in m.group(1).split(",")]
                bar = H.bar_self()
                print("  当前 self=%.4f" % bar)
                for a, x in zip(got, v):
                    if x > 1000:
                        print("    0x%x  %.0f  /1e6=%.3f  (bar*3.1e6=%.0f)"
                              % (a, x, x / 1e6, bar * 3105960))
            break


if __name__ == "__main__":
    main()
