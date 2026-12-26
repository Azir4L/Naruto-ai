"""mem_hp25 —— 就地 int32 比例链（不复位，对象不重建）

思路（此前从没同时满足过的三个条件）：
  1) 绝不点复位 —— 复位会重建对手 Fighter 对象，地址全废（这是历史全灭的真因）；
  2) int32 量纲 —— 血量大概率是原始整数（满血 3105960、半血 1552980 都是干净整数）；
  3) 无标度比例判据 —— 不猜 max，只用 v_now/v_prev 与血条 bar_now/bar_prev 对齐。

每次 --refine-rel 的输出把「当前值」写成新基线，所以可以串起来逐段收窄。
"""
import json
import subprocess
import sys
import time

sys.path.insert(0, "runtime")
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402

ADB = R.ADB if hasattr(R, "ADB") else "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
HUNT = "/data/local/tmp/nrthunt"
SKILL1 = (2064, 1264)
PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
SUMMON = (1096, 496)


def sh(cmd):
    return subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % cmd],
                          capture_output=True, text=True).stdout


def nrt(args):
    out = sh("%s %s" % (HUNT, args))
    print("   ", out.strip().replace("\n", "\n    ")[:900])
    return out


def pid():
    return sh("pidof com.tencent.KiHan").strip().split()[-1]


def bar():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def summon_hit(times=1):
    """开面板→改变敌人位置→关面板→点技能，保证命中。"""
    R.tap(*PANEL_OPEN)
    time.sleep(1.1)
    R.tap(*SUMMON)
    time.sleep(1.3)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.9)
    for _ in range(times):
        R.tap(*SKILL1)
        time.sleep(1.5)


def addrs_of(path):
    raw = subprocess.run([ADB, "-s", SERIAL, "pull", path, ".cap/_p.bin"],
                         capture_output=True).stdout
    import struct
    d = open(".cap/_p.bin", "rb").read()
    m, n, r, h = struct.unpack("<IIII", d[:16])
    if n == 0:
        return []
    return list(struct.unpack("<%dQ" % n, d[16:16 + 8 * n]))


def rel_band(ratio, tol=0.03):
    return max(0.0, ratio * (1 - tol)), min(1.5, ratio * (1 + tol))


def main():
    p = pid()
    print("pid =", p)

    # 复位到满血是允许的：它发生在第一次采样之前，之后再也不复位
    R.tap(1024, 88)
    time.sleep(1.6)
    b0 = bar()
    print("起点 bar=%.4f" % b0)

    print("[1] int32 宽区间采样（满血）")
    nrt("--pid %s --i32 --sample 0.4 --hz 2 --range 500000,3300000 --out /data/local/tmp/m1.bin" % p)

    prev = "/data/local/tmp/m1.bin"
    prev_bar = b0
    for step in range(1, 5):
        summon_hit(1)
        b = bar()
        if b > prev_bar:
            print("   !! 血量反涨（禁止回复被关？）bar %.4f -> %.4f" % (prev_bar, b))
            return
        ratio = b / prev_bar
        lo, hi = rel_band(ratio)
        print("[%d] bar %.4f -> %.4f  ratio=%.4f band=[%.4f,%.4f]" % (step + 1, prev_bar, b, ratio, lo, hi))
        out = "/data/local/tmp/m%d.bin" % (step + 1)
        nrt("--pid %s --refine-rel %s --rlo %.5f --rhi %.5f --out %s" % (p, prev, lo, hi, out))
        al = addrs_of(out)
        print("    survive=%d" % len(al))
        if not al:
            print("   → 0 存活，本轮失败")
            return
        if len(al) <= 40:
            print("    ", [hex(a) for a in al][:40])
        prev, prev_bar = out, b
        if len(al) <= 40:
            break

    print("最终候选文件", prev)


if __name__ == "__main__":
    main()
