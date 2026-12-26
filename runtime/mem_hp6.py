"""边打边采样，用轨迹（而非两个点）判定哪个地址是血量。

为什么换方法：
  用 `--sample` 拿两点（打前/打后）再 refine，会漏掉「血量对象被重建」的情况 ——
  上一轮 3 个候选第二次 refine 全掉出区间，很可能就是对象被回收重分配。
  但一个 8 秒、5Hz 的轨迹能同时看到「多次掉血」和「有没有回升」，判据强得多。

前提（本轮才真正成立）：坐标映射修好后攻击能稳定掉血，之前的所有扫描
都是在「血从来没变」的前提下做的，注定失败。
"""
import subprocess, time, sys, os, re

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "..", ".cap", "_hp6.png")
sys.path.insert(0, HERE)
import hp_bar, nrt_ring

ATTACK = (2340, 1200)


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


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


def bar():
    return hp_bar.red_ratio(grab(), *hp_bar.OPP_X)


def itap(pt):
    sh("input tap %d %d" % pt, timeout=20)


def ctl(c, timeout=20):
    sh("su -c '/data/local/tmp/nrtctl %s'" % c, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    if not out:
        raise RuntimeError("游戏没在跑，先 relaunch.py")
    return out.split()[0]


def walk(d, secs=0.35):
    ctl("move %d" % d)
    time.sleep(secs)
    ctl("release")
    time.sleep(0.08)


def main():
    p = pid()
    h0 = bar()
    print("pid=%s  opp 满血=%.4f" % (p, h0), flush=True)
    if h0 < 0.5:
        print("!! 血条不满，先复位再跑", flush=True)
        return

    lo = max(0.0, h0 - 0.13)
    hi = min(1.0, h0 + 0.01)
    secs, hz = 9.0, 5
    print("采样区间 [%.3f, %.3f]  时长 %.0fs @%dHz（期间持续攻击）" % (lo, hi, secs, hz),
          flush=True)

    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --sample %.0f --hz %d "
         "--range %.4f,%.4f --out /data/local/tmp/hp6.bin'" % (p, secs, hz, lo, hi)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    time.sleep(1.4)          # 等它建好候选表开始采样
    d = 2
    t_end = time.time() + secs - 0.8
    shots = 0
    while time.time() < t_end:
        walk(d, 0.3)
        for _ in range(4):
            itap(ATTACK)
            time.sleep(0.12)
        shots += 1
        if shots % 3 == 0:
            d = (d + 1) % 8
    out = proc.stdout.read()
    proc.wait()
    print(out.strip()[-500:], flush=True)
    h1 = bar()
    print("打完后 opp=%.4f  本段掉血 %.4f" % (h1, h0 - h1), flush=True)

    print("\n[analyze] ...", flush=True)
    res = sh("su -c '/data/local/tmp/nrthunt --pid %s --analyze /data/local/tmp/hp6.bin "
             "--min-drop 0.015 --top 15'" % p, timeout=300).stdout
    print(res.strip()[:4000], flush=True)


if __name__ == "__main__":
    main()
