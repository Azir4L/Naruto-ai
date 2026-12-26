"""点击 / 截图助手，处理 landscape 截图坐标 -> portrait 原生坐标 的 rot90 换算。

用法：
  py tap.py shot out.png              # 截图并缩放到 1280x720
  py tap.py tap 1317 725              # 按【截图坐标】点击（自动换算）
  py tap.py itap 1317 725             # 用 input tap（系统层，能点对话框）
  py tap.py text                      # 当前焦点窗口
"""
import os
import subprocess
import sys

ADB = os.environ.get("NRT_ADB", "D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")

PANEL_W, PANEL_H = 1440, 2560
SHOT_W, SHOT_H = 2560, 1440


def adb(*args, timeout=60):
    exe = ADB
    if os.path.exists("D:/MuMu Player 12/shell/adb.exe"):
        exe = "D:/MuMu Player 12/shell/adb.exe"
    p = subprocess.run([exe, "-s", SERIAL] + list(args),
                       capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def shot_to_native(lx, ly):
    """截图(2560x1440)坐标 -> 面板原生(1440x2560)坐标，rot90 映射。"""
    lx = max(0, min(SHOT_W - 1, int(lx)))
    ly = max(0, min(SHOT_H - 1, int(ly)))
    px = (PANEL_W - 1) - int(ly * PANEL_W / SHOT_H)
    py = int(lx * PANEL_H / SHOT_W)
    return px, py


def tap_shot(lx, ly, ms=60):
    """用 uinput rawtap 点截图坐标（游戏内 UI 有效）。"""
    px, py = shot_to_native(lx, ly)
    return adb("shell", "su -c '/data/local/tmp/nrtctl \"rawtap %d %d %d\"'" % (px, py, ms))


def itap_shot(lx, ly):
    """用 input tap 点截图坐标。

    【重要】实测本机 `input tap` 直接吃 2560x1440 横屏坐标（与截图一致），
    不做 rot90 换算；而 nrtctl 的 rawtap 吃的是 1440x2560 竖屏原生坐标。
    早期把 itap 也做了换算，导致点偏。
    """
    return adb("shell", "input tap %d %d" % (int(lx), int(ly)))


def screencap(out=".cap/live.png", small=True):
    rc, data, err = adb("exec-out", "screencap -p", timeout=60)
    if rc != 0 or not data:
        print("screencap failed", err[:200])
        return None
    with open(out, "wb") as f:
        f.write(data)
    if small:
        try:
            from PIL import Image
            im = Image.open(out)
            im.resize((1280, 720), Image.LANCZOS).save(out.replace(".png", "_s.png"))
        except Exception as e:
            print("resize skip", e)
    print("saved", out, len(data))
    return out


def focus():
    rc, out, _ = adb("shell", "dumpsys window | grep mCurrentFocus")
    print(out.decode("utf-8", "ignore").strip())
    rc, out, _ = adb("shell", "su -c 'pidof com.tencent.KiHan'")
    print("game pid:", out.decode("utf-8", "ignore").strip())


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "shot":
        screencap(sys.argv[2] if len(sys.argv) > 2 else ".cap/live.png")
    elif cmd == "tap":
        lx, ly = int(sys.argv[2]), int(sys.argv[3])
        px, py = shot_to_native(lx, ly)
        print("shot(%d,%d) -> native(%d,%d)" % (lx, ly, px, py))
        print(tap_shot(lx, ly))
    elif cmd == "itap":
        lx, ly = int(sys.argv[2]), int(sys.argv[3])
        print("input tap %d %d (直接横屏坐标)" % (lx, ly))
        print(itap_shot(lx, ly))
    elif cmd == "text":
        focus()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
