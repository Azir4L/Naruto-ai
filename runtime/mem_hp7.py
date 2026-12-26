"""血条几何修正后重做：血量可能存成「满值 int32」或「精确 1.0 的 float」。

背景：`hp_bar` 的对手窗口原来是 (1775,2239)，实际红条是 x=[1780..2231]，
右端多了 70 多像素背景 → 满血只读数到 0.9784，之前所有以「0.9784」为
基准的扫描区间全部错位。现在满血读数是 1.0 / 0.9978。

于是有两条新路线（都要求「打之后真的掉」才能筛）：
  A. int32 满值：满血 = 3105960，打掉 15% → 约 264 万。
     `--exact 3105960` 拿地址表，打一轮，`--refine --lo 2000000 --hi 3090000`。
  B. float 满值 1.0：满血 = 1.0，打掉 15% → 0.85。
     `--sample --range 0.9995,1.0005`，打一轮，`--refine --lo 0.70 --hi 0.93`。

两者都用「掉血幅度」筛，与量纲无关，比猜值域可靠。
"""
import subprocess, time, sys, os, re

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "..", ".cap", "_hp7.png")
sys.path.insert(0, HERE)
import hp_bar

ATTACK = (2340, 1200)


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def hunt(*args, timeout=300):
    return sh("su -c '/data/local/tmp/nrthunt %s'" % " ".join(str(a) for a in args),
              timeout=timeout).stdout


def grab(tries=5):
    import numpy as np
    from PIL import Image
    last = None
    for _ in range(tries):
        try:
            with open(TMP, "wb") as f:
                subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                               stdout=f, stderr=subprocess.DEVNULL, timeout=25)
            im = Image.open(TMP)
            im.load()
            return np.asarray(im.convert("RGB"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.15)
    raise RuntimeError("screencap: %s" % last)


def bars():
    im = grab()
    return (round(hp_bar.red_ratio(im, *hp_bar.SELF_X), 4),
            round(hp_bar.red_ratio(im, *hp_bar.OPP_X), 4))


def itap(pt):
    sh("input tap %d %d" % pt, timeout=20)


def ctl(c, timeout=20):
    sh("su -c '/data/local/tmp/nrtctl %s'" % c, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    if not out:
        raise RuntimeError("游戏没在跑")
    return out.split()[0]


def walk(d, secs=0.32):
    ctl("move %d" % d)
    time.sleep(secs)
    ctl("release")
    time.sleep(0.08)


def damage(target=0.10, rounds=12):
    """一直打到对手血条掉 >= target 为止，返回 (h0, h1)。"""
    h0 = bars()[1]
    h1 = h0
    d = 2
    for _ in range(rounds):
        walk(d, 0.32)
        for _ in range(5):
            itap(ATTACK)
            time.sleep(0.12)
        h1 = min(h1, bars()[1])
        if h0 - h1 >= target:
            break
        d = (d + 1) % 8
    return h0, h1


def parse_addrs(binpath):
    out = hunt("--pid", pid(), "--refine", binpath,
               "--lo", "0", "--hi", "0")   # 只为拿行数，不实际用
    return out


def run_float(p):
    print("\n=== B. float 满值 1.0 路线 ===", flush=True)
    s, o = bars()
    print("当前 bars self=%.4f opp=%.4f" % (s, o), flush=True)
    if o < 0.99:
        print("满血不是 1.0（%.4f），跳过 float 1.0 路线" % o, flush=True)
        return
    out = hunt("--pid", p, "--sample", "0.4", "--hz", "2",
               "--range", "0.9995,1.0005", "--out", "/data/local/tmp/hp7f.bin")
    print(out.strip()[-300:], flush=True)
    h0, h1 = damage(0.10)
    print("掉血 %.4f -> %.4f" % (h0, h1), flush=True)
    if h0 - h1 < 0.05:
        print("!! 没打中，本路线作废", flush=True)
        return
    out = hunt("--pid", p, "--refine", "/data/local/tmp/hp7f.bin",
               "--lo", "%.3f" % max(0.0, h1 - 0.03),
               "--hi", "%.3f" % min(1.0, h1 + 0.03),
               "--out", "/data/local/tmp/hp7f2.bin")
    print(out.strip()[-1200:], flush=True)


def run_int(p):
    print("\n=== A. int32 满值 3105960 路线 ===", flush=True)
    out = hunt("--pid", p, "--exact", "3105960",
               "--sample", "0.3", "--hz", "2", "--out", "/data/local/tmp/hp7i.bin")
    print(out.strip()[-400:], flush=True)
    h0, h1 = damage(0.10)
    print("掉血 %.4f -> %.4f" % (h0, h1), flush=True)
    if h0 - h1 < 0.05:
        print("!! 没打中，本路线作废", flush=True)
        return
    lo = int(3105960 * (h1 - 0.05))
    hi = int(3105960 * (h1 + 0.05))
    out = hunt("--pid", p, "--refine", "/data/local/tmp/hp7i.bin",
               "--lo", str(lo), "--hi", str(hi),
               "--out", "/data/local/tmp/hp7i2.bin")
    print(out.strip()[-1500:], flush=True)


def main():
    p = pid()
    print("pid =", p, flush=True)
    s, o = bars()
    print("bars self=%.4f opp=%.4f  (满血应为 1.0)" % (s, o), flush=True)
    run_int(p)
    run_float(p)


if __name__ == "__main__":
    main()
