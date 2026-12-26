#!/usr/bin/env python
"""
nrt_keys.py —— 宿主键盘注入（走 LDPlayer 键位映射层）

为什么需要它
------------
`nrtact` 走 uinput 虚拟触摸（`/dev/input/event7`），坐标硬编码在 `nrt_btn_pos`。
另一条路是「底层输入事件」：宿主用 `keybd_event` 发语义按键（W/A/S/D/J/U/I/O/SPACE/K/L），
由 LDPlayer 自己翻译成触摸事件写进 guest `/dev/input/event4`（实测坐标 0..2559 × 0..1439）。

键位来源（权威，实测确认是用户那套）
    D:\\leidian\\LDPlayer14\\vms\\customizeConfigs\\com.tencent.KiHan_2560x1440(火影).kmp
    WASD 左摇杆 / U 技能1 / I 技能2 / O 技能3 / J 普攻 / SPACE 替身 / K 密卷 / L 通灵

实测要点
--------
* LDPlayer 用全局低级键盘钩子，不强依赖前台（Chrome 在前台时按键仍进雷电）。
  但为了稳定还是先 `focus()` 一下。
* `adb shell input keyevent` **无效**（那是 guest 键盘事件，不经过映射层）。
* 只发 DOWN+UP 不够时改用 scan code（`KEYEVENTF_SCANCODE`），见 `send(..., scan=True)`。

用法
----
    import nrt_keys as K
    K.focus()
    K.tap('U')                     # 点一下技能1
    K.hold('W', 0.5)               # 按住 W 半秒（摇杆向上）
    K.move('W', 'D', 0.4)          # 斜向（同时按两个方向键）
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ---- 窗口 ----
LDP_CLASS = "LDPlayerMainFrame"

# ---- keybd_event 标志 ----
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

# ---- 虚拟键码（用户那套键位）----
VK = {
    "W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44,
    "J": 0x4A, "U": 0x55, "I": 0x49, "O": 0x4F,
    "K": 0x4B, "L": 0x4C, "SPACE": 0x20,
    "Y": 0x59, "H": 0x48, "V": 0x56, "F": 0x46, "M": 0x4D, "N": 0x4E,
    "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
    "5": 0x35, "6": 0x36, "7": 0x37, "9": 0x39, "0": 0x30,
}

# kmp 里的语义动作 → 按键（10000 归一化坐标仅作记录）
ACTION_KEY = {
    "attack":  "J",
    "skill1":  "U",
    "skill2":  "I",
    "skill3":  "O",
    "sub":     "SPACE",
    "scroll":  "K",
    "summon":  "L",
}

# 摇杆 8 向（0..7 顺时针，与 nrt_actions 一致：0=N 1=NE 2=E 3=SE 4=S 5=SW 6=W 7=NW）
DIR_KEYS = {
    0: ("W",),
    1: ("W", "D"),
    2: ("D",),
    3: ("S", "D"),
    4: ("S",),
    5: ("S", "A"),
    6: ("A",),
    7: ("W", "A"),
}

# 扫描码（Set 1 / PS-2），scan=True 时用
SCAN = {
    0x57: 0x11, 0x41: 0x1E, 0x53: 0x1F, 0x44: 0x20,
    0x4A: 0x24, 0x55: 0x16, 0x49: 0x17, 0x4F: 0x18,
    0x4B: 0x25, 0x4C: 0x26, 0x20: 0x39,
    0x59: 0x15, 0x48: 0x23, 0x56: 0x2F, 0x46: 0x21,
    0x4D: 0x32, 0x4E: 0x31,
}


# ---------------------------------------------------------------- 窗口
def find_window(name: str = LDP_CLASS):
    """找到 LDPlayer 主窗口句柄；找不到返回 0。"""
    hits = []

    def cb(h, _l):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, buf, 256)
        if buf.value == name:
            hits.append(h)
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(
        ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    for h in hits:
        if user32.IsWindowVisible(h):
            return h
    return hits[0] if hits else 0


def focus(hwnd: int = 0) -> int:
    """把雷电拉到前台。返回句柄（0 = 没找到）。"""
    if not hwnd:
        hwnd = find_window()
    if not hwnd:
        return 0
    fg = user32.GetForegroundWindow()
    tid_cur = user32.GetWindowThreadProcessId(fg, None)
    tid_dst = user32.GetWindowThreadProcessId(hwnd, None)
    if tid_cur != tid_dst:
        user32.AttachThreadInput(tid_cur, tid_dst, True)
    user32.ShowWindow(hwnd, 9)                 # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(hwnd)
    if tid_cur != tid_dst:
        user32.AttachThreadInput(tid_cur, tid_dst, False)
    return hwnd


def foreground() -> str:
    h = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, buf, 256)
    user32.GetClassNameW(h, cls, 256)
    return "%s | %s" % (cls.value, buf.value)


# ---------------------------------------------------------------- 按键
def _vk(key: str) -> int:
    k = key.upper()
    if k not in VK:
        raise KeyError("未知按键 %r（已知：%s）" % (key, ",".join(sorted(VK))))
    return VK[k]


def down(key: str, scan: bool = False) -> float:
    vk = _vk(key)
    t0 = time.perf_counter()
    if scan and vk in SCAN:
        user32.keybd_event(vk, SCAN[vk], KEYEVENTF_SCANCODE, 0)
    else:
        user32.keybd_event(vk, 0, 0, 0)
    return time.perf_counter() - t0


def up(key: str, scan: bool = False) -> float:
    vk = _vk(key)
    t0 = time.perf_counter()
    if scan and vk in SCAN:
        user32.keybd_event(vk, SCAN[vk], KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)
    else:
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    return time.perf_counter() - t0


def tap(key: str, hold: float = 0.05, scan: bool = False) -> float:
    """按一下。返回注入耗时（秒，不含 hold）。"""
    t0 = time.perf_counter()
    down(key, scan)
    time.sleep(hold)
    up(key, scan)
    return time.perf_counter() - t0


def hold(key: str, secs: float, scan: bool = False) -> None:
    down(key, scan)
    time.sleep(secs)
    up(key, scan)


def move(direction: int, secs: float = 0.4, scan: bool = False) -> None:
    """摇杆方向 0..7，按住 secs 秒。"""
    keys = DIR_KEYS[int(direction) % 8]
    for k in keys:
        down(k, scan)
    time.sleep(secs)
    for k in keys:
        up(k, scan)


def release_all(scan: bool = False) -> None:
    """保险：把所有已知键都抬起来。"""
    for k in VK:
        try:
            up(k, scan)
        except Exception:
            pass


def action(name: str, hold: float = 0.05, scan: bool = False) -> float:
    """语义动作 → 按键 → 点一下。name 见 ACTION_KEY。"""
    if name not in ACTION_KEY:
        raise KeyError("未知动作 %r（已知：%s）" % (name, ",".join(ACTION_KEY)))
    return tap(ACTION_KEY[name], hold, scan)


# ---------------------------------------------------------------- CLI
def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="LDPlayer 宿主按键注入")
    ap.add_argument("key", nargs="?", help="按键（W/A/S/D/J/U/I/O/K/L/SPACE）")
    ap.add_argument("--hold", type=float, default=0.05)
    ap.add_argument("--scan", action="store_true", help="用扫描码注入")
    ap.add_argument("--action", help="语义动作：attack/skill1/skill2/skill3/sub/scroll/summon")
    ap.add_argument("--move", type=int, help="摇杆方向 0..7")
    ap.add_argument("--secs", type=float, default=0.4, help="--move 的持续时间")
    ap.add_argument("--focus", action="store_true", default=True)
    ap.add_argument("--no-focus", dest="focus", action="store_false")
    ap.add_argument("--status", action="store_true", help="只打印窗口/前台信息")
    a = ap.parse_args()

    hwnd = find_window()
    if a.status:
        print("hwnd=%d foreground=%s" % (hwnd, foreground()))
        return 0

    if a.focus:
        focus(hwnd)
        time.sleep(0.12)
    print("hwnd=%d foreground=%s" % (hwnd, foreground()))

    if a.action:
        dt = action(a.action, a.hold, a.scan)
        print("action %s -> key %s  耗时 %.2f ms" % (a.action, ACTION_KEY[a.action], dt * 1000))
    elif a.move is not None:
        t0 = time.perf_counter()
        move(a.move, a.secs, a.scan)
        print("move %d (%.2fs) 耗时 %.1f ms" % (a.move, a.secs, (time.perf_counter() - t0) * 1000))
    elif a.key:
        dt = tap(a.key, a.hold, a.scan)
        print("tap %s  耗时 %.2f ms" % (a.key, dt * 1000))
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
