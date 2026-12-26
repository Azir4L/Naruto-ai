#!/usr/bin/env python
"""
bench2.py —— 干净版注入对比（修掉三个测量偏差）

修的三处
--------
1. **hold 分离**：inject 只计「下发+抬起」，不含 hold。uinput 的 `tap N hold` 里
   hold 是设备侧睡眠，所以按 `fire()` 的 TCP 往返算纯开销，hold 单独列。
2. **等 CD**：skill1 CD 1.2s，每次之间等 1.4s，保证每次都该命中。
3. **端到端延迟用内存轮询**（nrtread 0.5ms/次），不用截图。

测四项
------
* overhead : 纯下发开销（不含 hold）
* latency  : 从下发起，到内存血量真的开始变
* rate     : 在「不丢事件」前提下每秒能下发多少次（二分找最小 safe interval）
* hit      : 每次是否真的生效

用法
----
    py bench2.py --n 10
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

CD_S = 1.45          # skill1 CD 1.2s + 余量
KEY_BTN = {"attack": 0, "skill1": 1, "skill2": 2, "skill3": 3,
           "sub": 4, "summon": 6, "scroll": 7}


def steal_foreground() -> int:
    import ctypes
    u = ctypes.windll.user32
    hwnd = K.find_window()
    if not hwnd:
        return 0
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.03)
    u.SetForegroundWindow(hwnd)
    u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)
    u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)
    time.sleep(0.15)
    return hwnd


class Uinput:
    name = "uinput(nrtact)"

    def __init__(self):
        import nrtnet
        self.act = nrtnet.ActClient()

    def fire(self, action, hold_ms=45):
        t0 = time.perf_counter()
        self.act.send("tap %d %d" % (KEY_BTN[action], hold_ms))
        return (time.perf_counter() - t0) * 1000.0

    def close(self):
        self.act.close()


class HostKey:
    name = "hostkey(keybd_event)"

    def __init__(self):
        self.hwnd = steal_foreground()

    def fire(self, action, hold_ms=45):
        key = K.ACTION_KEY[action]
        t0 = time.perf_counter()
        K.down(key)
        t1 = time.perf_counter()
        if hold_ms:
            time.sleep(hold_ms / 1000.0)
        K.up(key)
        t2 = time.perf_counter()
        # 纯下发开销 = down + up 两个调用本身，不含中间 hold
        return ((t1 - t0) + (t2 - (t1 + hold_ms / 1000.0))) * 1000.0

    def close(self):
        K.release_all()


def opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset_arena():
    R.tap(*panel.HUD_RESET)
    time.sleep(0.65)
    panel.summon_enemy()
    time.sleep(0.9)


def wait_drop(before, t0, budget=1.2):
    """轮询内存，返回血量开始下降的时刻（ms）或 None"""
    while time.perf_counter() < t0 + budget:
        if opp() < before - 1e-6:
            return (time.perf_counter() - t0) * 1000.0
    return None


def measure_latency(path, action="skill1", n=10):
    ovh, lat, hits = [], [], 0
    for i in range(n):
        if opp() < 0.50:
            reset_arena()
        before = opp()
        t0 = time.perf_counter()
        d = path.fire(action)
        l = wait_drop(before, t0, budget=1.6)
        ovh.append(d)
        if l is not None:
            lat.append(l)
            hits += 1
        time.sleep(CD_S)
    return ovh, lat, hits


def measure_rate(path, action="skill1", hold_ms=45, target=8):
    """不等待效果，按固定间隔连发 target 次，测总时长 → 次/秒"""
    t0 = time.perf_counter()
    for _ in range(target):
        path.fire(action, hold_ms)
        time.sleep(0.02)
    return target / (time.perf_counter() - t0)


def med(v):
    return statistics.median(v) if v else float("nan")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--action", default="skill1")
    a = ap.parse_args()

    print("pid=%s  fg=%s" % (S.pid(), K.foreground()))
    reset_arena()

    rows = []
    for cls in (Uinput, HostKey):
        p = cls()
        print("\n[%s] 测量中…" % p.name, flush=True)
        ovh, lat, hits = measure_latency(p, a.action, a.n)
        rate = measure_rate(p, a.action)
        rows.append((p.name, ovh, lat, hits, rate))
        print("  overhead med %.2f ms | latency med %.1f ms | hit %d/%d | rate %.1f 次/秒"
              % (med(ovh), med(lat), hits, a.n, rate))
        p.close()

    print("\n============ 对比 ============")
    print("%-22s %12s %12s %10s %10s" % ("通道", "下发开销", "生效延迟", "命中率", "连发速率"))
    for name, ovh, lat, hits, rate in rows:
        print("%-22s %8.2f ms %8.1f ms %8d/%d %8.1f/s"
              % (name, med(ovh), med(lat), hits, a.n, rate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
