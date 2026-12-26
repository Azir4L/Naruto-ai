"""游戏崩溃后自动重登并进训练场。

为什么需要它：nrthunt 的全量 rw 扫描（1.9GB）在 8GB 内存的雷电上会把
KiHan 挤崩（logcat 无崩溃记录，是被 system 静默杀掉）。每次崩溃都要
手点 6~7 个界面才能回到训练场，固化成脚本省时间。

坐标全部是 2560x1440 横屏截图坐标，`input tap` 直接吃、不做 rot90 换算。
"""
import subprocess, time, sys, os

try:
    import nrtquiet  # noqa: F401  屏蔽 adb.exe 弹窗（m23836）
except Exception:
    pass

# ★ 2026-11-17 MuMu 迁移：原来写死 LDPlayer14 + emulator-5554。崩后重登的全部
#   动作（截图/tap/focus 轮询）都走 sh()，写死时每条都 device-not-found，
#   于是「重登」只会在原地空转。改走统一解析（env 仍最高优先）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adb_path import find_adb as _find_adb, find_serial as _find_serial  # noqa: E402

ADB = _find_adb()
S = _find_serial()
PKG = "com.tencent.KiHan"
ACT = "com.tencent.KiHan/com.tencent.KiHan.MainActivity"
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "..", ".cap", "_relaunch.png")


def sh(cmd, timeout=30):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def su(cmd, timeout=60):
    return sh("su -c '%s'" % cmd, timeout=timeout)


def tap(x, y, wait=0.6):
    sh("input tap %d %d" % (x, y))
    time.sleep(wait)


def pid():
    out = su("pidof %s" % PKG).stdout.strip()
    return out.split()[0] if out else None


def focus():
    out = sh("dumpsys window | grep -m1 mCurrentFocus").stdout
    return out.strip()


DEVP = "/data/local/tmp/_grab.png"


def grab(tries=3):
    """截图。

    2026-11-02 起 `exec-out screencap -p` 在雷电上会挂死（adb server 重启后
    pipe 卡住，25 s 超时），改成「设备侧写文件 + pull」稳定在 ~0.5 s。
    """
    from PIL import Image
    import numpy as np
    last = None
    for _ in range(tries):
        try:
            subprocess.run([ADB, "-s", S, "shell", "screencap -p " + DEVP],
                           capture_output=True, timeout=20)
            subprocess.run([ADB, "-s", S, "pull", DEVP, TMP],
                           capture_output=True, timeout=20)
            im = Image.open(TMP)
            im.load()
            return np.asarray(im.convert("RGB"))
        except Exception as e:      # noqa: BLE001
            last = e
            time.sleep(0.3)
    raise last


def shot(name):
    from PIL import Image
    im = grab()
    Image.fromarray(im).resize((960, 540), Image.LANCZOS).save(
        os.path.join(HERE, "..", ".cap", name + ".png"))
    return im


def main():
    print("== 启动 ==", flush=True)
    su("am force-stop %s; sleep 2; am start -n %s" % (PKG, ACT), timeout=60)
    # 着色器预热 90~120 秒，期间屏幕只有进度条；先傻等再轮询截图
    time.sleep(100)
    p = pid()
    print("pid =", p, flush=True)

    # 2026-11-02 逐屏核对过的坐标（2560x1440 横屏，input tap 直接吃）
    steps = [
        ("协议勾选", (208, 1213), 1.0),
        ("与安卓好友玩", (2120, 1075), 5.0),
        ("选服开始游戏", (1275, 1205), 16.0),
        ("关公告", (2164, 176), 2.0),
        ("决斗场", (1288, 707), 5.0),
        ("练习", (2386, 992), 6.0),
        ("自由练习", (1280, 939), 8.0),
    ]
    for name, (x, y), wait in steps:
        print("tap", name, (x, y), flush=True)
        tap(x, y, wait)

    shot("after_login")
    print("焦点:", focus(), flush=True)
    print("pid:", pid(), flush=True)


if __name__ == "__main__":
    main()
