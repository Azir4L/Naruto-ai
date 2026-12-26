"""精确对照验证血量字段：同一秒内读内存对 + 读血条，看比例是否一致。

候选：0x7894fdf275d0 (int32 cur) / +4 (int32 max=228)，实测 207/228=0.9079 vs 血条 0.9071。

验证要求（缺一不可）：
  A. 静置：内存不变，血条不变
  B. 打一下：内存下降，血条同步下降，且 ratio 一致
  C. 打死后换人：max 可能变、cur 归满（这是 3v3 换角色）

用法：py verify_hp.py [地址]
"""
import os
import re
import subprocess
import sys
import time

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar
import relaunch as R

SKILL1 = (2064, 1264)
PANEL_OPEN = (72, 504)
SUMMON = (1096, 496)
PANEL_CLOSE = (1344, 392)
RESET = (1024, 88)


def sh(cmd, timeout=120):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def read_pair(addr):
    """一次读 cur/max（int32），返回 (cur, max, ratio)。"""
    a2 = "0x%x" % (int(addr, 16) + 4)
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s,%s "
           "--rounds 1 --interval 100 --i32'" % (R.pid(), addr, a2))
    for line in sh(cmd).stdout.splitlines():
        m = re.search(r'"v":\[([-\d.]+),([-\d.]+)\]', line)
        if m:
            c, mx = int(float(m.group(1))), int(float(m.group(2)))
            return c, mx, (c / mx if mx else 0.0)
    return None, None, None


def bar():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def probe(addr, tag):
    c, mx, r = read_pair(addr)
    b = bar()
    print("  %-10s mem=%s/%s ratio=%s   bar=%.4f   Δ=%s"
          % (tag, c, mx, ("%.4f" % r) if r is not None else "-", b,
             ("%+.4f" % (r - b)) if r is not None else "-"), flush=True)
    return c, mx, r, b


def main():
    addr = sys.argv[1] if len(sys.argv) > 1 else "0x7894fdf275d0"
    print("addr=%s pid=%s" % (addr, R.pid()), flush=True)

    print("\n[A] 静置 3 帧")
    for i in range(3):
        probe(addr, "idle%d" % i)
        time.sleep(1.2)

    print("\n[B] 打一发 skill1")
    R.tap(*SKILL1)
    time.sleep(1.5)
    probe(addr, "after")

    print("\n[C] 再打两发")
    for i in range(2):
        R.tap(*SKILL1)
        time.sleep(1.5)
        probe(addr, "hit%d" % i)

    print("\n[D] 复位（应回到满血）")
    R.tap(*RESET)
    time.sleep(2.2)
    probe(addr, "reset")

    print("\n[E] 改敌人位置后再看")
    R.tap(*PANEL_OPEN); time.sleep(1.3)
    R.tap(*SUMMON); time.sleep(1.5)
    R.tap(*PANEL_CLOSE); time.sleep(1.1)
    probe(addr, "summon")


if __name__ == "__main__":
    main()
