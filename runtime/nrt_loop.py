#!/usr/bin/env python
"""
nrt_loop.py —— 阶段 2：宏动作闭环（纯内存读写，不做截图定位）

闭环形状（deepseek 六阶段方案的验收项）：
    read state_t  →  inject action_t  →  wait  →  read state_{t+1}

关键点：
  1. 状态来自 `nrt_state.read()`（/proc/pid/mem 读 Lua TValue int32），不截图。
  2. 动作走 `nrtact` 的持久 TCP（9701），不用 `adb shell input tap`。
     nrtact 内置按钮坐标已于 2026-11-02 全量重标定，见 device/nrtact.c。

用法：
    py nrt_loop.py --bench 60            # 计时基准：跑 60 步，报 Hz / 掉血 / 延迟
    py nrt_loop.py --fight 100           # 实战：靠近 + 放技能，报到血与命中率
    py nrt_loop.py --read-hz            # 只测读取频率（不注入）

依赖：nrt_state（血量内存定位）、nrtnet（TCP 客户端）、panel（面板开关/召唤）
"""
import argparse
import json
import os
import sys
import time

import nrt_state as S

# ★ 2026-11-17 MuMu 迁移：原来是纯硬编码（连 env 都不看），MuMu 上一条 adb 都发不出去。
#   改成与 nrt_env / nrt_state / addr_live 同一套解析。
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from adb_path import find_adb as _find_adb, find_serial as _find_serial
    ADB, SERIAL = _find_adb(), _find_serial()
except Exception:
    ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
    SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")

# 技能索引 -> nrtact 内置按钮号（与 device/nrtact.c 的 nrt_btn_pos 一致）
BTN = {
    "attack": 0,
    "skill1": 1,
    "skill2": 2,
    "skill3": 3,
    "sub": 4,
    "summon": 6,
    "scroll": 7,
}
# 走位：nrtact 的 8 向（0=N 1=NE 2=E 3=SE 4=S 5=SW 6=W 7=NW，8=still）
DIR = {"N": 0, "NE": 1, "E": 2, "SE": 3, "S": 4, "SW": 5, "W": 6, "NW": 7}


class Act:
    """nrtact 持久连接（一行一条指令）。"""

    def __init__(self):
        import nrtnet
        self.c = nrtnet.ActClient()

    def send(self, cmd):
        self.c.send(cmd)

    def tap(self, name, hold_ms=None):
        idx = BTN[name] if isinstance(name, str) else int(name)
        if hold_ms is None:
            self.send("tap %d" % idx)
        else:
            self.send("combo %d %d" % (idx, hold_ms))

    def move(self, d, secs=0.4):
        self.send("move %d" % (DIR[d] if isinstance(d, str) else int(d)))
        time.sleep(secs)
        self.send("release")

    def pair(self, a, b, gap=90):
        """「划」式派生技：两个按钮在 gap 毫秒内先后点。"""
        self.send("pair %d %d %d" % (BTN[a], BTN[b], gap))

    def close(self):
        try:
            self.c.close()
        except Exception:
            pass


def hp_only():
    """只读血量（不截图、不校验），最快路径。返回 (self_ratio, opp_ratio)。"""
    st = S.read(validate=False, with_orbs=False)
    return st["self"]["ratio"], st["opp"]["ratio"]


def bench(n=60, hold=0.12):
    """计时基准：每步 = 读血 → 放一技能 → 等 → 读血，统计延迟与掉血。"""
    act = Act()
    lat_read, lat_tap = [], []
    t_all = time.time()
    hp_s, hp_o = hp_only()
    dealt = 0.0
    hits = 0
    for i in range(n):
        t0 = time.time()
        act.tap("skill1")
        lat_tap.append((time.time() - t0) * 1000)
        time.sleep(hold)
        t1 = time.time()
        s2, o2 = hp_only()
        lat_read.append((time.time() - t1) * 1000)
        if o2 < hp_o - 1e-4:
            dealt += hp_o - o2
            hits += 1
        hp_s, hp_o = s2, o2
        if i % 10 == 0:
            print("  step %3d  self %.3f opp %.3f  dmg累计 %.3f" % (i, s2, o2, dealt))
        if o2 <= 0.002:
            act.tap("attack")     # 复位用 HUD 不行，这里只是打个空把节奏拉回
            break
    dt = time.time() - t_all
    print("=== bench ===")
    print("steps %d  time %.1fs  Hz %.2f" % (n, dt, n / max(1e-6, dt)))
    print("read  lat avg %.1f ms  p95 %.1f ms" % (
        sum(lat_read) / max(1, len(lat_read)),
        sorted(lat_read)[int(len(lat_read) * 0.95)] if lat_read else 0))
    print("tap   lat avg %.1f ms" % (sum(lat_tap) / max(1, len(lat_tap))))
    print("hits %d/%d  dealt %.4f" % (hits, n, dealt))
    act.close()


def fight(n=100):
    """实战闭环：近身 → 技能轮转，靠内存掉血判断命中。"""
    act = Act()
    hp_s, hp_o = hp_only()
    dealt = 0.0
    hits = 0
    t0 = time.time()
    for i in range(n):
        name = ("skill3", "skill1", "skill2", "skill1")[i % 4]
        act.tap(name)
        time.sleep(0.5)
        s2, o2 = hp_only()
        if o2 < hp_o - 1e-4:
            dealt += hp_o - o2
            hits += 1
            print("  [%02d] %-6s  opp %.3f -> %.3f  累计掉血 %.3f" % (i, name, hp_o, o2, dealt))
        else:
            # 打空就往对手方向走一步（对手方向只能靠 HUD 猜，这里用「向前」）
            act.move("E", 0.25)
        hp_s, hp_o = s2, o2
        if o2 <= 0.002 or s2 <= 0.002:
            print("  对局结束 opp=%.3f self=%.3f" % (o2, s2))
            break
    dt = time.time() - t0
    print("=== fight ===")
    print("用时 %.1fs  命中 %d/%d  总伤害 %.4f  最终 self %.3f opp %.3f"
          % (dt, hits, n, dealt, hp_s, hp_o))
    act.close()


def read_hz(n=100):
    """只测读取：不注入，看纯内存读取的真实频率。"""
    t0 = time.time()
    lat = []
    for i in range(n):
        t = time.time()
        hp_only()
        lat.append((time.time() - t) * 1000)
    dt = time.time() - t0
    print("read-only: %d 次  %.2f s  Hz %.2f  avg %.1f ms  p95 %.1f ms"
          % (n, dt, n / dt, sum(lat) / len(lat), sorted(lat)[int(len(lat) * 0.95)]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", type=int, default=0)
    ap.add_argument("--fight", type=int, default=0)
    ap.add_argument("--read-hz", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not os.path.isdir(CAP):
        os.makedirs(CAP, exist_ok=True)

    if args.bench:
        bench(args.bench)
    elif args.fight:
        fight(args.fight)
    elif args.read_hz:
        read_hz()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
