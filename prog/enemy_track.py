# -*- coding: utf-8 -*-
"""敌人攻击期间逐帧采样，判定哪些候选地址是「对手」的活体坐标。

思路：开 panel.SW_ENEMY_ATK 让 AI 对手自由移动，每 0.5s 读一次全部候选，
输出每地址的值序列与总变化幅度。我方地址应基本不动（除非被击退），
对手地址应持续变化。

用法（runtime/ 下）:
    py -u ../prog/enemy_track.py --file ../.cap/cand3.txt [--sec 14] [--n 9]
"""
import json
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


def arg(name, d=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else d


def ipid():
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def rd(pid, addr, n):
    b = MD.read(pid, addr, n * 16, gap=0.0)
    if not b or len(b) < n * 16:
        return None
    out = []
    for k in range(n):
        v, f = struct.unpack_from("<qq", b, k * 16)
        out.append(v / SC if f == 1 else None)
    return out


def main():
    f = arg("--file")
    addrs = [int(ln.strip(), 16) for ln in open(f, encoding="utf-8")
             if ln.strip() and not ln.startswith("#")]
    sec = float(arg("--sec", "14", float))
    n = int(arg("--n", "9", int))
    pid = ipid()
    print("[pid %d] addrs=%d" % (pid, len(addrs)), flush=True)

    os.chdir(RT)
    import panel
    # 先复位，保证双方分开站位
    for _ in range(2):
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
        time.sleep(0.5)
    time.sleep(2.0)
    panel.set_switch(panel.SW_ENEMY_ATK, True)

    series = {a: [] for a in addrs}
    t0 = time.time()
    while time.time() - t0 < sec:
        for a in addrs:
            series[a].append(rd(pid, a, n))
        time.sleep(0.5)
    panel.set_switch(panel.SW_ENEMY_ATK, False)

    print("\n[frames] %d" % len(series[addrs[0]]), flush=True)
    summary = []
    for a in addrs:
        ser = [s for s in series[a] if s]
        if not ser:
            print("\n== 0x%x ==  读失败" % a)
            continue
        # 用 slot0 作为 x、slot1 作为 z 的代表
        xs = [s[0] for s in ser]
        zs = [s[1] for s in ser]
        def amp(v):
            v2 = [x for x in v if x is not None]
            return (max(v2) - min(v2)) if len(v2) >= 2 else 0.0
        ax_, az_ = amp(xs), amp(zs)
        # 有多少帧真的变了
        moved = 0
        for i in range(1, len(ser)):
            p, q = ser[i - 1], ser[i]
            if p[0] is None or q[0] is None:
                continue
            if abs(q[0] - p[0]) > 0.05 or abs(q[1] - p[1]) > 0.05:
                moved += 1
        summary.append((ax_ + az_, a, ax_, az_, moved, len(ser)))
        print("\n== 0x%x ==  xAmp=%.3f  zAmp=%.3f  movedFrames=%d/%d"
              % (a, ax_, az_, moved, len(ser)))
        print("   x: " + " ".join("n/a" if v is None else "%.2f" % v for v in xs))
        print("   z: " + " ".join("n/a" if v is None else "%.2f" % v for v in zs))
    summary.sort(reverse=True)
    print("\n[rank by total amp]")
    for tot, a, ax_, az_, moved, nf in summary:
        print("  0x%-16x amp=%7.3f  moved %d/%d" % (a, tot, moved, nf))
    json.dump({"pid": pid, "series": {hex(a): series[a] for a in addrs}},
              open(os.path.join(HERE, "..", ".cap", "enemy_track.json"), "w"))
    print("\n[saved] .cap/enemy_track.json")


if __name__ == "__main__":
    main()
