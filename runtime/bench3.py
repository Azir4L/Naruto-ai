#!/usr/bin/env python
"""
bench3.py —— 决定「选哪条通道」的两个关键项

1. focus 独立性：宿主按键在雷电**不在前台**时还能不能生效？
   做法：把 Chrome 抢回前台，再发 U，看血量是否下降。
2. 真实连发上限：以固定间隔连发 attack（CD 0.25s 太长，改用 move 步进更干净），
   用 uinput 的 move / hostkey 的 W 按住，分别测「多少个事件真的被游戏吃到」。

用法
----
    py bench3.py
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_keys as K
import nrt_state as S
import panel
import relaunch as R

KEY_BTN = {"attack": 0, "skill1": 1, "skill2": 2, "skill3": 3,
           "sub": 4, "summon": 6, "scroll": 7}


def opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset_arena():
    R.tap(*panel.HUD_RESET)
    time.sleep(0.65)
    panel.summon_enemy()
    time.sleep(0.9)


def steal_foreground(hwnd):
    import ctypes
    u = ctypes.windll.user32
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.03)
    u.SetForegroundWindow(hwnd)
    u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)
    u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)
    time.sleep(0.15)


def give_foreground_to_other():
    """把前台交还给 Chrome（或任何非雷电窗口）"""
    import ctypes
    u = ctypes.windll.user32
    chrome = []

    def cb(h, _l):
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, cls, 256)
        if cls.value == "Chrome_WidgetWin_1" and u.IsWindowVisible(h):
            chrome.append(h)
        return True

    from ctypes import wintypes
    u.EnumWindows(ctypes.WINFUNCTYPE(
        ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    if not chrome:
        return 0
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.03)
    u.SetForegroundWindow(chrome[0])
    time.sleep(0.2)
    return chrome[0]


def test_focus_independence():
    print("\n=========== 前台独立性 ===========")
    hwnd = K.find_window()

    for tag, prep in (("雷电在前台", lambda: steal_foreground(hwnd)),
                      ("Chrome 在前台", give_foreground_to_other)):
        reset_arena()
        prep()
        time.sleep(0.15)
        fg = K.foreground()
        before = opp()
        K.down("U")
        time.sleep(0.05)
        K.up("U")
        hit = False
        t0 = time.perf_counter()
        while time.perf_counter() < t0 + 1.6:
            if opp() < before - 1e-6:
                hit = True
                break
        print("  %-16s fg=%-40s → %s" % (tag, fg[:40], "生效" if hit else "**没生效**"))
        time.sleep(0.6)


def test_burst_rate():
    """连发 skill1 间隔 40ms，看有多少次真的记到血（CD 内的会被吞）"""
    print("\n=========== 连发吞并情况 ===========")
    import nrtnet
    act = nrtnet.ActClient()
    hwnd = K.find_window()

    for name in ("uinput", "hostkey"):
        reset_arena()
        if name == "hostkey":
            steal_foreground(hwnd)
        before = opp()
        drops = 0
        t0 = time.perf_counter()
        for i in range(12):
            if name == "uinput":
                act.send("tap 1 45")
            else:
                K.down("U")
                time.sleep(0.045)
                K.up("U")
            time.sleep(0.04)
        elapsed = time.perf_counter() - t0
        # 记录最终掉了多少「档」（血条按 0.097 一档 ≈ 一次命中）
        after = opp()
        time.sleep(1.2)
        after2 = opp()
        dmg = before - min(after, after2)
        n_hits = round(dmg / 0.0973)
        print("  %-10s 12 次连发用 %.2fs（%.1f 次/秒）血 %.3f→%.3f 约 %d 次生效"
              % (name, elapsed, 12 / elapsed, before, min(after, after2), n_hits))
        time.sleep(0.8)

    act.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-burst", action="store_true")
    a = ap.parse_args()

    print("pid=%s" % S.pid())
    reset_arena()
    test_focus_independence()
    if not a.skip_burst:
        test_burst_rate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
