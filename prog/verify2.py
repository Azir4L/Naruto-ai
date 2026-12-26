# -*- coding: utf-8 -*-
"""self/opp 双目标归属验证。

对给定两个地址做四段动作，每段后读两地址：
  1) 复位后基线
  2) 走 E（我方位置必须变）
  3) 走 W 回来
  4) summon_enemy（对手应被传到我方位置 → 对手坐标应跳到 self 附近）

用法（runtime/ 下）:
    py -u ../prog/verify2.py <self_addr> <opp_addr> [--sec 2.5]
"""
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"


def ipid():
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def pos(pid, addr):
    b = MD.read(pid, addr, 96, gap=0.0)
    if not b or len(b) < 96:
        return None
    w = [struct.unpack_from("<qq", b, k * 16)[0] / SC for k in range(6)]
    # slot0 与 slot3/6 相同（A 轴），slot1/2/5 相同（B 轴）
    return (w[0], w[1])


def show(tag, a, b):
    def f(p):
        return "n/a" if p is None else "(A=%8.3f B=%8.3f)" % p
    print("  %-14s self=%s  opp=%s" % (tag, f(a), f(b)))


def main():
    sa, oa = int(sys.argv[1], 16), int(sys.argv[2], 16)
    sec = 2.5
    if "--sec" in sys.argv:
        sec = float(sys.argv[sys.argv.index("--sec") + 1])
    pid = ipid()
    print("[pid %d] self=0x%x opp=0x%x" % (pid, sa, oa), flush=True)
    act = nrtnet.ActClient()
    os.chdir(RT)
    import panel

    def reset():
        for _ in range(2):
            subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
            time.sleep(0.5)
        time.sleep(2.0)

    def walk(d):
        act.send("reset")
        act.send("move %d" % d)
        time.sleep(sec)
        act.send("move 8")
        time.sleep(0.6)
        act.send("reset")

    reset()
    show("0 基线", pos(pid, sa), pos(pid, oa))
    walk(2)
    show("1 走E", pos(pid, sa), pos(pid, oa))
    walk(6)
    show("2 走W回", pos(pid, sa), pos(pid, oa))
    panel.summon_enemy()
    time.sleep(2.6)
    show("3 传送对手", pos(pid, sa), pos(pid, oa))
    time.sleep(1.0)
    show("4 再读一次", pos(pid, sa), pos(pid, oa))
    act.close()


if __name__ == "__main__":
    main()
