"""touch_stick.py —— 走位通道（1.80.80.8 起唯一有效的那条）

背景（2026-11-15 实测）
----------------------
1.79 时代 `nrtact` 的 uinput 注入（`move <dir>` / `act1 <idx>`）一直可用。
1.80.80.8 更新后实测：

    通道                                 结果
    nrtact move 6（slot0）                frame_diff 0.73 ≈ 待机 → 无位移
    nrtact act1 9（slot1）                0.78 ≈ 待机 → 连技能键也没响应
    nrtact rawdown/rawmove（slot2）       无位移
    直写 /dev/input/event7（真触摸屏）    无位移
    adb shell input swipe                偶发有效，按住期不稳
    adb shell input motionevent          ★ 稳定有效（DOWN/MOVE/UP 三段可跨进程续接）

结论：`nrtact` 的 uinput 通道在本版本整体失效，**必须走 `adb shell input motionevent`**。
`act1` 是否还有效需单独验证（同一次测量里它也是待机值）。

几何（本版本重新标定，与 1.79 的 437,1105 不同）
------------------------------------------------
中心 (470,1300)、行程 r=320 @ logical 2560×1440。八向实测（先用被测方向的
**反向**把角色拉离墙，否则会因贴墙误判为失效）：

    N 48.39  NE 48.41  E 48.56  SE 48.57
    SW 49.67  W 45.72  NW 46.46   （center=(470,1300) r=320）

S 需要特殊按下点：从 (470,1300) 往 y+320 会撞屏幕底边被 clamp 到 1400，
实际行程只剩 100px 落进死区。改用 DOWN(350,1200) → MOVE(350,1430) 得 48.95。

判据
----
**只能用 `runtime/act_guard.frame_diff()`**（RAW 帧 `[::4,::4]` 灰度均值差）。
本版本待机基线 0.5~0.85，真实位移 20~50。所有自造判据都被证伪过：
SAD 模板匹配（会被斗篷飘动/樱花污染，报 30 而两帧其实一样）、
青色脚环质心（锁到右下技能图标）、金发质心（锁到顶栏头像）、
变化像素数（技能特效也能刷满）。

踩过的坑
--------
- `settings get system show_touches` 必须为 0。它为 1 时画面上那个「跟着手指走
  的白球」是 Android 系统触摸指示器，**不是游戏的摇杆反馈** —— 曾据此误判
  「输入被游戏吃进了」。
- 测方向前必须往反向走 1.6s 拉开距离。固定往一个方向「回中」会把角色推到墙上，
  之后所有朝墙的方向都测出「无位移」，看起来像通道坏了。向左三向曾因此全废。
"""
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

_ap = __import__("adb_path")
ADB = os.environ.get("LD_ADB") or _ap.find_adb()
SERIAL = os.environ.get("LD_SERIAL") or _ap.find_serial()

# ---- 本版本标定值（1.80.80.8，logical 2560x1440）----
CX, CY, R = 470, 1300, 320
LOGIC_W, LOGIC_H = 2560, 1440

DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]
SQ2 = math.sqrt(2.0)

# 需要特殊按下点的方向（默认按下点在圆心）
DOWN_OVERRIDE = {
    "S": (350, 1200),
}

# 待机基线 0.5~0.85，位移 20~50
DIFF_MOVED = 12.0

_state = {"down": False, "dir": None, "tx": 0, "ty": 0}


def _clamp(x, y):
    # 下边界 1438：实测 DOWN(350,1200)→MOVE(350,1430) 位移 48.95，
    # 而 MOVE(470,1400) 只有 26.58 —— 底边余量要留够
    return (max(2, min(LOGIC_W - 2, int(x))),
            max(2, min(1438, int(y))))


# ★ 2026-12-12：常驻 adb shell（adb_shell.py）。每命令 39.8 ms -> 7.4 ms。
#   motionevent 的 DOWN/MOVE/UP 三段跨进程续接本来就成立，常驻串行反而更安全。
def _mt(*args, timeout=20):
    try:
        import adb_shell
        _sh = adb_shell.get()
        return _sh.run("input motionevent %s" % " ".join(str(a) for a in args),
                       timeout=timeout)
    except Exception:                    # noqa: BLE001
        # 常驻通道不可用时退回一次性 adb（保持可用性，不静默失效）
        cmd = [ADB, "-s", SERIAL, "shell", "input", "motionevent"]
        cmd += [str(a) for a in args]
        try:
            return subprocess.run(cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return None


def target(direction, cx=CX, cy=CY, r=R):
    """该方向的 logical 触点 (x, y)

    注意：行程是从**按下点**算的，不是从圆心。S 的按下点被上移到 (350,1200)，
    所以 S 的触点也必须从那个点往下加，否则会变成斜向 SE。
    """
    if isinstance(direction, str):
        direction = DIRS.index(direction)
    d0 = down_point(direction)
    return _clamp(d0[0] + DX[int(direction)] * r,
                  d0[1] + DY[int(direction)] * r)


def down_point(direction):
    if isinstance(direction, str):
        nm = direction
    else:
        nm = DIRS[int(direction)]
    return DOWN_OVERRIDE.get(nm, (CX, CY))


_ENSURED = {"done": False}


def ensure(force=False):
    """关掉系统触摸指示器（它为 1 时画面上会出现误导性的白球）。

    ★ 2026-12-12：原来每次 AdbActClient 构造都跑两次 settings put（各 ~40 ms），
      现在走常驻 shell 且只做一次（进程内幂等）。
    """
    if _ENSURED["done"] and not force:
        return
    try:
        import adb_shell
        sh = adb_shell.get()
        for key in ("show_touches", "pointer_location"):
            sh.run("settings put system %s 0" % key, timeout=8)
        _ENSURED["done"] = True
        return
    except Exception:                    # noqa: BLE001
        pass
    for key in ("show_touches", "pointer_location"):
        try:
            subprocess.run([ADB, "-s", SERIAL, "shell", "settings", "put",
                            "system", key, "0"], capture_output=True, timeout=10)
        except subprocess.TimeoutExpired:
            pass
    _ENSURED["done"] = True


def press(direction, settle=0.06):
    """按下并推向该方向，手指保持不放（角色持续移动）"""
    if isinstance(direction, str):
        direction = DIRS.index(direction)
    dx0, dy0 = down_point(direction)
    tx, ty = target(direction)
    if not _state["down"]:
        _mt("DOWN", dx0, dy0)
        time.sleep(0.05)
    else:
        _state["down"] = False   # 已在按，直接改目标点（Android 允许多点续接）
    _mt("MOVE", tx, ty)
    _state.update(down=True, dir=int(direction), tx=tx, ty=ty)
    if settle:
        time.sleep(settle)
    return tx, ty


def still(settle=0.05):
    """松手（停下）"""
    if _state["down"]:
        _mt("UP", _state["tx"], _state["ty"])
        _state.update(down=False, dir=None)
    if settle:
        time.sleep(settle)


def release():
    still()


def push(direction, hold=0.5, settle=0.05):
    """按住 hold 秒再松（一次性位移）"""
    press(direction, settle=0)
    time.sleep(hold)
    still(settle=settle)


def pull_away(direction, hold=1.6, settle=0.5):
    """往被测方向的反向走一段，把角色拉离那一侧的墙"""
    if isinstance(direction, str):
        direction = DIRS.index(direction)
    opp = (int(direction) + 4) % 8
    push(opp, hold=hold)
    time.sleep(settle)
    return DIRS[opp]


def probe(direction, samples=4, gap=0.3, avoid_wall=True, pull_hold=1.6):
    """推该方向并返回 frame_diff 最大值；> DIFF_MOVED 视为真的走动了

    默认先往反向拉开距离（贴墙会让任何方向都测成 0）。
    """
    import act_guard as AG
    if avoid_wall:
        pull_away(direction, hold=pull_hold)
    dx0, dy0 = down_point(direction)
    tx, ty = target(direction)
    _mt("DOWN", dx0, dy0)
    time.sleep(0.09)
    _mt("MOVE", tx, ty)
    a = AG._frame()
    best = 0.0
    for _ in range(samples):
        time.sleep(gap)
        b = AG._frame()
        if a is not None and b is not None and a.shape == b.shape:
            import numpy as np
            best = max(best, float(np.abs(a - b).mean()))
    _mt("UP", tx, ty)
    time.sleep(0.4)
    _state.update(down=False, dir=None)
    return best


def selfcheck(secs=1.0):
    """八向自检，返回 {方向: frame_diff}"""
    import act_guard as AG
    ensure()
    row = {}
    for nm in DIRS:
        f0 = AG._frame()
        push(nm, hold=secs)
        time.sleep(0.15)
        f1 = AG._frame()
        if f0 is None or f1 is None or f0.shape != f1.shape:
            row[nm] = -1.0
            continue
        import numpy as np
        row[nm] = float(np.abs(f0 - f1).mean())
    return row


if __name__ == "__main__":
    print("走位通道 touch_stick：中心 (%d,%d) 行程 %d  @ %dx%d"
          % (CX, CY, R, LOGIC_W, LOGIC_H))
    print("S 特殊按下点 %s" % (DOWN_OVERRIDE,))
    print("\n八向触点：")
    for i, nm in enumerate(DIRS):
        tx, ty = target(i)
        d0 = down_point(i)
        print("  %-2s DOWN(%4d,%4d) MOVE(%4d,%4d)  行程 %5.1f"
              % (nm, d0[0], d0[1], tx, ty, math.hypot(tx - d0[0], ty - d0[1])))
    if "--check" in sys.argv:
        print("\n八向自检（每向先往反向拉 1.6s）：")
        for nm in DIRS:
            v = probe(nm)
            print("  %-2s %6.2f %s" % (nm, v, "★" if v > DIFF_MOVED else " "))
