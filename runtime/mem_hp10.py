"""用「复位回血」当唯一变量，抓真实血量字段。

判据比之前所有方案都干净：
  1. 现在血条是 X（比如 0.85），先按 float 采样 [X-0.006, X+0.006]
  2. 点训练场顶栏「复位」，对手血量瞬间回到 1.0
  3. refine-rel 只要 now/base ∈ [1.10, 1.25] 的地址

血量字段必须精确满足这个比例；计时器、动画进度、伤害数字都不会因为
「点复位」而整体抬高 18%。这一条把噪声一次性清掉。
"""
import subprocess, time, io, os, sys
import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar

TMP = "/data/local/tmp"


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    return out.split()[0] if out else None


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def grab():
    path = "../.cap/_hp10.png"
    with open(path, "wb") as f:
        subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                       stdout=f, stderr=subprocess.DEVNULL, timeout=25)
    im = Image.open(path)
    im.load()
    return np.asarray(im.convert("RGB"))


def bar():
    return hp_bar.red_ratio(grab(), *hp_bar.OPP_X)


def sample(p, lo, hi, out="/data/local/tmp/hp10.bin"):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %f,%f --out %s'" % (p, lo, hi, out))
    r = sh(cmd, timeout=300)
    line = [l for l in r.stdout.splitlines() if "[cand]" in l or "[stable]" in l]
    print("  ", line, flush=True)


def refine_rel(p, rlo, rhi, src="/data/local/tmp/hp10.bin",
               out="/data/local/tmp/hp10r.bin"):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel %s "
           "--rlo %f --rhi %f --out %s'" % (p, src, rlo, rhi, out))
    r = sh(cmd, timeout=300)
    print(r.stdout.strip()[-1500:], flush=True)


def main():
    p = pid()
    print("pid", p, flush=True)

    # 先把血打下去，制造一个明确的「低血」状态
    for i in range(24):
        itap(2340, 1200)
        time.sleep(0.15)
    time.sleep(0.6)
    x = bar()
    print("低血 bar=%.4f" % x, flush=True)
    if x > 0.95:
        print("血量没掉下去，先确认游戏在训练场且能命中，退出")
        return

    lo, hi = x - 0.006, x + 0.006
    print("sample [%.4f,%.4f]" % (lo, hi), flush=True)
    sample(p, lo, hi)

    # 复位回满
    for xx in (700, 620, 560):
        itap(xx, 52)
        time.sleep(0.35)
    time.sleep(1.2)
    y = bar()
    print("复位后 bar=%.4f" % y, flush=True)

    ratio = y / x
    print("期望比例 %.4f" % ratio, flush=True)
    refine_rel(p, ratio * 0.94, ratio * 1.06)


if __name__ == "__main__":
    main()
