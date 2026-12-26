# -*- coding: utf-8 -*-
"""
kbd.py —— 宿主侧键盘注入（WASD 走模拟器官方键位映射层）

为什么用键盘而不是算摇杆触点
----------------------------
2026-12-12 用户反馈（m04375 / m04397）：
    「你的四向位移不够精准啊，我看到你想往右移动，但是摇杆往右下」
    「你找到的这个坐标链路应该是没问题的，就是你模拟触摸不够精准，
      可以试试直接模拟输入 WASD 来移动吗？」

手算触点的问题：摇杆是**模拟量**，游戏按「触点相对盘心的方向 + 距离」解算。
我们的 CX,CY,R=(470,1300,320) 与实测盘心 (400~436,1100~1120)/R≈70~150 差得远，
触点被推到盘外 → 方向解算整体偏斜（N 变 NE、E 变 SE）。

雷电把宿主键盘 WASD 映射成 guest 里的摇杆拖动（keymap 的 ClassKeyboardDisc），
所以我们只发「W 按下/抬起」，方向与幅度由模拟器自己算 —— 天然精准，
而且天然支持斜向（W+D 同按 = 右上）。

实现
----
* keybd_event：全局注入，只对**前台窗口**生效 → 必须先 focus(hwnd)。
  实测 LDPlayerMainFrame 收 keybd_event 有效（见 .tmp/_kbd1.py 结果）。
* 同时提供 PostMessageW 模式（post=True），不抢焦点但很多模拟器不认。
* 扫描码模式（KEYEVENTF_SCANCODE）对 DirectInput/RawInput 更兼容，默认开。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

user32 = ctypes.windll.user32

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

# 只放摇杆与常用键；动作键（J/K/L 之类）由模拟器 keymap 决定，不在这里硬编码
VK = {
    "W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "SPACE": 0x20, "ENTER": 0x0D, "ESC": 0x1B, "TAB": 0x09,
    "SHIFT": 0x10, "CTRL": 0x11, "ALT": 0x12,
    "0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
    "5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39,
}
for _c in "QWERTYUIOPASDFGHJKLZXCVBNM":
    VK[_c] = ord(_c)
VK["J"] = 0x4A

# 八向 → 需要同时按住的键
DIR_KEYS = {
    "N": ("W",), "S": ("S",), "E": ("D",), "W": ("A",),
    "NE": ("W", "D"), "SE": ("S", "D"), "SW": ("S", "A"), "NW": ("W", "A"),
    "STILL": (),
}


def vk_of(name):
    n = str(name).strip().upper()
    if n in VK:
        return VK[n]
    if len(n) == 1:
        return ord(n)
    raise KeyError("unknown key %r" % name)


# ---------- SendInput（首选通道） ----------
# 实测（2026-12-12 16:39，pid=3265）：
#   SendInput(scancode)  → D:+4.50  A:-4.68  W:+1.87  S:-1.87   ← 四向全部有效
#   keybd_event(wVk)     → D:+4.50  W:+1.87                     ← 有效
#   keybd_event(scancode)→ D:+4.50  W: 0.00  S: 0.00            ← W/S 失效！
# ⇒ keybd_event + KEYEVENTF_SCANCODE 在 W/S 上被丢掉（wVk 与 scancode 组合的历史坑），
#   必须用 SendInput。往下 down()/up() 默认走 SendInput。
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


def send_input(vk, is_up=False, scancode=True):
    """SendInput 注入一次按键事件。返回实际投递条数（0 = 被 UIPI/前台限制拒掉）。"""
    vk = int(vk)
    inp = _INPUT()
    inp.type = 1                                    # INPUT_KEYBOARD
    inp.u.ki.wVk = 0 if scancode else vk
    inp.u.ki.wScan = (_scan(vk) if scancode else 0)
    flags = 0
    if scancode:
        flags |= KEYEVENTF_SCANCODE
    if vk in (0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x24, 0x23):
        flags |= KEYEVENTF_EXTENDEDKEY
    if is_up:
        flags |= KEYEVENTF_KEYUP
    inp.u.ki.dwFlags = flags
    inp.u.ki.time = 0
    inp.u.ki.dwExtraInfo = 0
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _scan(vk):
    return user32.MapVirtualKeyW(int(vk), 0) & 0xFF


def down(vk, scancode=True):
    """按下。默认 SendInput(scancode)；返回投递条数。"""
    return send_input(vk, False, scancode)


def up(vk, scancode=True):
    """抬起。默认 SendInput(scancode)；返回投递条数。"""
    return send_input(vk, True, scancode)


def down_ke(vk, scancode=True):
    """退路：keybd_event（W/S 在 scancode 模式下会失效，只在 SendInput 被拒时用）。"""
    vk = int(vk)
    user32.keybd_event(vk, _scan(vk) if scancode else 0,
                       KEYEVENTF_SCANCODE if scancode else 0, 0)


def up_ke(vk, scancode=True):
    vk = int(vk)
    user32.keybd_event(vk, _scan(vk) if scancode else 0,
                       (KEYEVENTF_SCANCODE if scancode else 0) | KEYEVENTF_KEYUP, 0)


def tap_key(name, ms=60, scancode=True):
    vk = vk_of(name)
    down(vk, scancode)
    time.sleep(max(0.0, ms / 1000.0))
    up(vk, scancode)
    return ms


def post(hwnd, vk, is_up=False, scancode=True):
    """不抢焦点的方式：直接往窗口消息队列塞 WM_KEYDOWN。多数模拟器不认，备用。"""
    vk = int(vk)
    sc = _scan(vk)
    lparam = 1 | (sc << 16)
    if is_up:
        lparam |= (1 << 30) | (1 << 31)
        msg = WM_KEYUP
    else:
        msg = WM_KEYDOWN
    return bool(user32.PostMessageW(int(hwnd), msg, vk, lparam))


class Pad:
    """摇杆键盘封装：press('NE') 会按住 W+D，release 全放。"""

    def __init__(self, hwnd=None, scancode=True, auto_focus=True):
        self.hwnd = hwnd
        self.scancode = bool(scancode)
        self._held = set()
        self.focused = False
        if auto_focus and hwnd:
            self.focus()

    def focus(self, hwnd=None):
        h = int(hwnd or self.hwnd or 0)
        if not h:
            return False
        try:
            if user32.IsIconic(h):
                user32.ShowWindow(h, 9)      # SW_RESTORE
            user32.SetForegroundWindow(h)
            time.sleep(0.05)
        except Exception:
            return False
        self.focused = bool(user32.GetForegroundWindow() == h)
        return self.focused

    @property
    def held(self):
        return sorted(self._held)

    def press_dir(self, direction, hwnd=None):
        """按住某方向（八向）。返回按住后仍在生效的键集合。"""
        want = set(DIR_KEYS.get(str(direction).upper(), ()))
        # 先放掉不再需要的
        for k in list(self._held):
            if k not in want:
                up(vk_of(k), self.scancode)
                self._held.discard(k)
        # 再按下新需要的
        for k in sorted(want):
            if k not in self._held:
                down(vk_of(k), self.scancode)
                self._held.add(k)
        return self.held

    def release(self):
        for k in sorted(self._held):
            up(vk_of(k), self.scancode)
        self._held.clear()

    def hold_dir(self, direction, ms=500, hwnd=None):
        self.press_dir(direction, hwnd)
        time.sleep(max(0.0, ms / 1000.0))
        self.release()
        return ms

    def __enter__(self):
        return self

    def __exit__(self, *a):
        try:
            self.release()
        except Exception:
            pass
        return False


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mumu_win as MW
    h = MW.find_device_window()
    print("hwnd", hex(h) if h else None)
    p = Pad(h)
    print("focus", p.focused, "fg", hex(user32.GetForegroundWindow()))
    for d in ("N", "NE", "E", "SE", "S", "SW", "W", "NW"):
        p.hold_dir(d, 80)
        print("  ", d, "ok")
