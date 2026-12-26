"""全局找奥义点字段：小整数全内存采样 → 放奥义 → 只留变成 0 的

思路：
  1. `--i32 --sample 2.5 --hz 2 --range 3,4` 全内存抓「值 ∈ {3,4}」的 int32
  2. 面板「奥义」让敌人 4 → 0
  3. `--refine --lo 0 --hi 0.5` 只留变成了 0 的地址

    py probe_orbs5.py
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P
import relaunch as R

HUNT = S.HUNT
BIN = "/data/local/tmp/orb.bin"
LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "orb.bin")


def run(args, timeout=180):
    return S.sh("%s --pid %s %s" % (HUNT, S.pid(), args), timeout=timeout)


def main():
    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    R.tap(*P.HUD_RESET)
    time.sleep(1.3)
    print("复位完成，敌人奥义点应满")

    t0 = time.time()
    out = run("--i32 --sample 2.5 --hz 2 --range 3,4 --out %s" % BIN)
    print("采样 %.0fs" % (time.time() - t0))
    for ln in out.splitlines():
        if "cand" in ln or "stable" in ln or "sample" in ln:
            print("  " + ln.strip())

    print("面板奥义（敌人 4 → 0）…")
    P.cast("奥义", wait_after=2.4)
    time.sleep(1.0)

    # 只留变成 0 的
    out2 = run("--refine %s --lo 0 --hi 0.5 --out %s" % (BIN, BIN))
    for ln in out2.splitlines():
        print("  " + ln.strip())

    subprocess.run([S.ADB, "-s", S.SERIAL, "pull", BIN, LOCAL], capture_output=True)
    try:
        import struct
        d = open(LOCAL, "rb").read()
        m, cnt, r, h = struct.unpack("<IIII", d[:16])
        addrs = struct.unpack("<%dQ" % cnt, d[16:16 + 8 * cnt])
        print("\n剩余 %d 个地址：" % cnt)
        for a in addrs[:40]:
            print("  0x%x" % a)
        # 读出当前值验证
        if addrs:
            v = S.read_words(list(addrs[:40]))
            print("\n当前值：", [S.sgn(x) for x in v])
    except Exception as e:
        print("解析失败", e)


if __name__ == "__main__":
    main()
