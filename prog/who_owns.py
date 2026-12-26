# -*- coding: utf-8 -*-
"""三态观察同一地址：贴身(idle) → 让敌人攻击跑开 → 复位。判断该结构属于我方还是对手/相机。

用法（runtime/ 下）:
    py -u ../prog/who_owns.py --addr 0x7950c89f16e0 [--n 9] [--wait 6]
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

SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def ipid():
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def rd(pid, addr, n):
    b = MD.read(pid, addr, n * 16, gap=0.0)
    out = []
    for k in range(n):
        v, f = struct.unpack_from("<qq", b, k * 16)
        out.append(v / SC if f == 1 else None)
    return out


def fmt(v):
    return " ".join("  none  " if x is None else "%9.4f" % x for x in v)


def main():
    addr = int(arg("--addr", "0", str), 16)
    n = int(arg("--n", "9", int))
    wait = float(arg("--wait", "6", float))
    pid = ipid()
    os.chdir(RT)
    import panel
    print("[pid %d] 0x%x" % (pid, addr))
    print("  T0 idle        : %s" % fmt(rd(pid, addr, n)))
    print("  [act] 开敌人攻击")
    panel.set_switch(panel.SW_ENEMY_ATK, True)
    time.sleep(wait)
    print("  T1 enemy-atk   : %s" % fmt(rd(pid, addr, n)))
    time.sleep(wait)
    print("  T2 enemy-atk   : %s" % fmt(rd(pid, addr, n)))
    print("  [act] 关敌人攻击 + 复位")
    panel.set_switch(panel.SW_ENEMY_ATK, False)
    for _ in range(2):
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
        time.sleep(0.55)
    time.sleep(2.0)
    print("  T3 reset       : %s" % fmt(rd(pid, addr, n)))


if __name__ == "__main__":
    main()
