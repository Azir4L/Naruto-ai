"""mem_hp26 —— 找我方（自机）血量字段

对手的血已定位：0x78937a6b5018/5020（3 组副本 50d8/50e0、50e8/50f0）。
自己的一组不在同一位置，且满血时 cur==max 无法区分。

方法 = mem_hp25 的成功套路（int32 宽扫 + 就地比例链 + 不复位），
只是「制造掉血」的手改成：开面板「敌人攻击」让我方挨打，然后再关掉。
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
BIN = "/data/local/tmp/nrthunt"
PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
ENEMY_ATK = (444, 294)
RESET = (1024, 88)
HP_FULL = 3105960


def sh(cmd):
    return subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % cmd],
                          capture_output=True, text=True).stdout


def nrt(*args):
    return sh("%s --pid %d %s" % (BIN, pid(), " ".join(str(a) for a in args)))


_PID = [0]


def pid():
    if _PID[0]:
        return _PID[0]
    out = sh("pidof com.tencent.KiHan").strip().split()
    _PID[0] = int(out[0]) if out else 0
    return _PID[0]


def bar_self():
    return hp_bar.red_ratio(R.grab(), *hp_bar.SELF_X)


def bar_opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def blue(im, x, y, w=52, h=14):
    crop = im[y - h:y + h, x - w:x + w]
    if crop.size == 0:
        return 0.0
    b, g, r = crop[:, :, 0].astype(int), crop[:, :, 1].astype(int), crop[:, :, 2].astype(int)
    return float(((b > 170) & (g > 110) & (r < 150)).mean())


def enemy_attack(on, wait=0.0):
    R.tap(*PANEL_OPEN)
    time.sleep(1.1)
    is_on = blue(R.grab(), *ENEMY_ATK) > 0.05
    if is_on != on:
        R.tap(*ENEMY_ATK)
        time.sleep(0.6)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.8)
    if wait:
        time.sleep(wait)


def hurt_self(target=0.80, tries=8):
    """开敌人攻击把我方血量压到 target 附近再关掉。"""
    for i in range(tries):
        x = bar_self()
        print("  self=%.4f" % x)
        if x <= target:
            enemy_attack(False)
            return x
        enemy_attack(True, wait=1.0)
    enemy_attack(False)
    return bar_self()


def addrs_of(out):
    """输出是一行里塞了多个 {..} 的数组，必须正则全取。"""
    import re
    return [int(m, 16) for m in re.findall(r'"addr"\s*:\s*"(0x[0-9a-fA-F]+)"', out)]


def main():
    print("pid=%d" % pid())
    R.tap(*RESET)
    time.sleep(1.6)
    print("复位后 self=%.4f opp=%.4f" % (bar_self(), bar_opp()))

    # 保证「禁止回复」「敌人攻击」都关掉，避免采样期间血量漂移
    enemy_attack(False)

    print("[1] 宽区间 int32 采样")
    nrt("--i32", "--sample", "0.45", "--hz", "2", "--range", "500000,3300000",
        "--out", "/data/local/tmp/shp.bin")

    print("[2] 让我方掉血")
    x = hurt_self(0.78)
    time.sleep(0.6)
    x = bar_self()
    print("  伤后 self=%.4f  ratio=%.4f" % (x, x))

    lo, hi = x * 0.97, x * 1.03
    print("[3] 就地窄带 refine [%.4f, %.4f]" % (lo, hi))
    out = nrt("--i32", "--refine-rel", "/data/local/tmp/shp.bin",
              "--rlo", "%.6f" % lo, "--rhi", "%.6f" % hi,
              "--out", "/data/local/tmp/shp2.bin")
    print(out[-800:])
    got = addrs_of(out)
    print("  候选 %d 个" % len(got))
    for a in got[:40]:
        print("   0x%x" % a)

    if not got:
        return
    print("[4] watch 复核")
    w = nrt("--i32", "--watch", ",".join("0x%x" % a for a in got[:16]), "--rounds", "1")
    print(w[-1200:])


if __name__ == "__main__":
    main()
