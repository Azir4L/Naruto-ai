"""对照实验：证明 hp_opp 的「掉血」到底是不是点击造成的。

三组对照：
1. idle —— 完全不点击，只贴合距离后连拍 12 帧血条。
2. empty —— 点击场地中间的空白（1000,700，那里没有任何按钮）。
3. corner —— 点击左上角空白（300,300）。
4. real —— 点击网格里命中率最高的 (2440,960)。

如果 idle/empty/corner 也出现同样的 ~0.1 掉血，说明 hp_bar 的读数在被
别的东西污染（木桩自愈节奏、伤害数字弹窗、或我方/敌方血条读反），
那么此前所有「命中」判定全部作废，必须先把读数修对。
"""
import subprocess, time, sys, os
import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar, nrt_ring

_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "_ctl.png")


def grab(tries=4):
    last = None
    for _ in range(tries):
        try:
            with open(_TMP, "wb") as f:
                subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                               stdout=f, stderr=subprocess.DEVNULL, timeout=20)
            im = Image.open(_TMP)
            im.load()
            return np.asarray(im.convert("RGB"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.12)
    raise RuntimeError(f"screencap failed: {last}")


def itap(x, y):
    subprocess.run([ADB, "-s", S, "shell", f"input tap {x} {y}"],
                   capture_output=True, timeout=15)


def ctl(c, timeout=15):
    subprocess.run([ADB, "-s", S, "shell", f"su -c '/data/local/tmp/nrtctl {c}'"],
                   capture_output=True, timeout=timeout)


def bars(img):
    return (hp_bar.red_ratio(img, *hp_bar.SELF_X),
            hp_bar.red_ratio(img, *hp_bar.OPP_X))


def close_in(target=0.22, tries=12):
    for _ in range(tries):
        loc = nrt_ring.locate(grab())
        d = loc.get("dist")
        if d is not None and d <= target:
            return d
        k = nrt_ring.aim_dir(loc) if d is not None else 2
        ctl(f"move {k}")
        time.sleep(0.45)
        ctl("release")
        time.sleep(0.1)
    return nrt_ring.locate(grab()).get("dist")


def run(name, pt, taps=12, gap=0.16):
    d = close_in()
    s0, o0 = bars(grab())
    if pt is not None:
        for _ in range(taps):
            itap(*pt)
            time.sleep(gap)
    lo_s, lo_o = s0, o0
    for _ in range(6):
        s, o = bars(grab())
        lo_s, lo_o = min(lo_s, s), min(lo_o, o)
        time.sleep(0.05)
    print(f"{name:8s} pt={pt} dist={d}  "
          f"self {s0:.4f}->{lo_s:.4f} ({s0-lo_s:+.4f})   "
          f"opp  {o0:.4f}->{lo_o:.4f} ({o0-lo_o:+.4f})", flush=True)


def main():
    print("=== 对照：不点击 / 点空白 ===", flush=True)
    run("idle", None)
    run("empty", (1000, 700))
    run("corner", (300, 300))
    print("=== 真点按钮 ===", flush=True)
    run("real", (2440, 960))
    run("real2", (2440, 960))


if __name__ == "__main__":
    main()
