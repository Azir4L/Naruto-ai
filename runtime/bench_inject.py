#!/usr/bin/env python
"""
bench_inject.py —— 「uinput 虚拟触摸」vs「宿主按键」两条注入通道的实测对比

三条指标
--------
1. inject  : 从发出指令到指令返回的耗时（纯注入开销）
2. detect  : 从发出指令到内存里血量真的变了的时间（端到端生效延迟）
3. rate    : 连续发 N 次，总耗时 → 每秒能发多少次（吞吐上限）

用法
----
    py bench_inject.py                 # 两路各测 12 次
    py bench_inject.py --n 20
    py bench_inject.py --rounds 5      # 每路 5 轮，每轮 12 次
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

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"


# ---------------------------------------------------------------- 两路注入
class UinputPath:
    """nrtact：设备侧 uinput 虚拟触摸，坐标硬编码"""

    name = "uinput(nrtact)"
    KEY_BTN = {"attack": 0, "skill1": 1, "skill2": 2, "skill3": 3,
               "sub": 4, "summon": 6, "scroll": 7}

    def __init__(self):
        import nrtnet
        self.act = nrtnet.ActClient()

    def fire(self, action: str, hold_ms: int = 50) -> float:
        btn = self.KEY_BTN[action]
        t0 = time.perf_counter()
        self.act.send("tap %d %d" % (btn, hold_ms))
        return (time.perf_counter() - t0) * 1000.0

    def close(self):
        self.act.close()


class HostKeyPath:
    """宿主 keybd_event → LDPlayer 键位映射 → guest /dev/input/event4"""

    name = "hostkey(keybd_event)"

    def __init__(self):
        self.hwnd = steal_foreground()

    def fire(self, action: str, hold_ms: int = 50) -> float:
        key = K.ACTION_KEY[action]
        t0 = time.perf_counter()
        K.down(key)
        time.sleep(hold_ms / 1000.0)
        K.up(key)
        return (time.perf_counter() - t0) * 1000.0

    def close(self):
        K.release_all()


def steal_foreground() -> int:
    """把雷电抢到前台（先敲 ALT 绕过前台锁定）"""
    import ctypes
    u = ctypes.windll.user32
    hwnd = K.find_window()
    if not hwnd:
        return 0
    u.keybd_event(0x12, 0, 0, 0)
    u.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.03)
    u.SetForegroundWindow(hwnd)
    u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)   # HWND_TOPMOST + NOSIZE|NOMOVE
    u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)   # HWND_NOTOPMOST
    time.sleep(0.15)
    return hwnd


# ---------------------------------------------------------------- 测量
def reset_arena(settle: float = 1.0) -> None:
    R.tap(*panel.HUD_RESET)
    time.sleep(0.7)
    panel.summon_enemy()
    time.sleep(settle)


def opp_ratio() -> float:
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def measure(path, action="skill1", n=12, need_hit=True):
    """返回 (inject_ms 列表, detect_ms 列表)"""
    inj, det = [], []
    for i in range(n):
        if need_hit and opp_ratio() < 0.30:
            reset_arena()
        before = opp_ratio()
        t0 = time.perf_counter()
        dt_inj = path.fire(action)
        # 轮询内存直到血变了
        deadline = t0 + 1.5
        seen = None
        while time.perf_counter() < deadline:
            now = opp_ratio()
            if now < before - 1e-6:
                seen = (time.perf_counter() - t0) * 1000.0
                break
        inj.append(dt_inj)
        if seen is not None:
            det.append(seen)
        time.sleep(0.45)
    return inj, det


def throughput(path, action="skill1", n=20):
    """连发 n 次（不等效果），测每秒能发多少次"""
    t0 = time.perf_counter()
    for _ in range(n):
        path.fire(action, hold_ms=30)
    return n / (time.perf_counter() - t0)


def pct(v, p):
    if not v:
        return float("nan")
    s = sorted(v)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return s[k]


def report(tag, inj, det):
    print("  %-20s inject  n=%2d  med %6.1f ms  p90 %6.1f  min %6.1f" %
          (tag, len(inj), statistics.median(inj), pct(inj, 90), min(inj)))
    if det:
        print("  %-20s detect  n=%2d  med %6.1f ms  p90 %6.1f  min %6.1f" %
              ("", len(det), statistics.median(det), pct(det, 90), min(det)))
    else:
        print("  %-20s detect  n= 0  （没有观察到掉血）" % "")


def main() -> int:
    ap = argparse.ArgumentParser(description="注入通道性能对比")
    ap.add_argument("--n", type=int, default=12, help="每路测多少次")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--action", default="skill1")
    ap.add_argument("--throughput", type=int, default=20)
    a = ap.parse_args()

    print("pid=%s" % S.pid())
    reset_arena()

    paths = [UinputPath(), HostKeyPath()]
    all_res = {}
    for r in range(a.rounds):
        if a.rounds > 1:
            print("\n--- round %d/%d ---" % (r + 1, a.rounds))
        for p in paths:
            print("\n[%s]" % p.name)
            inj, det = measure(p, a.action, a.n)
            report(p.name, inj, det)
            all_res.setdefault(p.name, {"inj": [], "det": []})
            all_res[p.name]["inj"] += inj
            all_res[p.name]["det"] += det
            tput = throughput(p, a.action, a.throughput)
            print("  %-20s rate    %5.1f 次/秒（连发 %d 次）" % ("", tput, a.throughput))
            all_res[p.name].setdefault("rate", []).append(tput)

    print("\n================ 汇总 ================")
    for name, d in all_res.items():
        report(name, d["inj"], d["det"])
        r = d.get("rate", [])
        print("  %-20s rate    %5.1f 次/秒" % ("", statistics.mean(r) if r else float("nan")))

    for p in paths:
        p.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
