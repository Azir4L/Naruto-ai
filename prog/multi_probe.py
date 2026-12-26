# -*- coding: utf-8 -*-
"""对多个候选地址做「动作序列 × 多点读数」的批量归属判别。

动作序列：
  B0 基线 → 走 E → B1 → 走 W 回来 → B2 → summon_enemy（把对手传到我身上）→ B3
  → 开敌人攻击等 5s → B4 → 关 + 复位 → B5

判定：
  B0→B1 变化 且 B1→B2 反向变化  → 跟随「我」
  B2→B3（对手被传送）突变         → 跟随「对手」
  全程不动                        → 静态锚点

用法（runtime/ 下）:
    py -u ../prog/multi_probe.py --file ../.cap/cand.txt [--n 9] [--sec 2.5]
cand.txt 每行一个十六进制地址。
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
import nrtnet  # noqa: E402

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
    if not b or len(b) < n * 16:
        return [None] * n
    out = []
    for k in range(n):
        v, f = struct.unpack_from("<qq", b, k * 16)
        out.append(v / SC if f == 1 else None)
    return out


def snap(pid, addrs, n):
    return {a: rd(pid, a, n) for a in addrs}


def walk(act, d, sec):
    act.send("reset")
    act.send("move %d" % d)
    time.sleep(sec)
    act.send("move 8")
    time.sleep(0.5)
    act.send("reset")


def reset_btn():
    for _ in range(2):
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
        time.sleep(0.55)
    time.sleep(1.8)


def brief(v):
    return " ".join(" none  " if x is None else "%7.3f" % x for x in v)


def main():
    f = arg("--file", None)
    if f:
        addrs = []
        for ln in open(f, encoding="utf-8"):
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                addrs.append(int(ln, 16))
    else:
        addrs = [int(x, 16) for x in arg("--addr", "").replace(" ", "").split(",") if x.strip()]
    n = int(arg("--n", "9", int))
    sec = float(arg("--sec", "2.5", float))
    pid = ipid()
    act = nrtnet.ActClient()
    print("[pid %d] addrs=%d n=%d" % (pid, len(addrs), n), flush=True)
    for a in addrs:
        print("   cand 0x%x" % a)
    reset_btn()
    S = {}
    S["B0"] = snap(pid, addrs, n)
    walk(act, 2, sec)
    S["B1_E"] = snap(pid, addrs, n)
    walk(act, 6, sec)
    S["B2_W"] = snap(pid, addrs, n)
    os.chdir(RT)
    import panel
    panel.summon_enemy()
    time.sleep(2.6)
    S["B3_summon"] = snap(pid, addrs, n)
    panel.set_switch(panel.SW_ENEMY_ATK, True)
    time.sleep(5.0)
    S["B4_enemyatk"] = snap(pid, addrs, n)
    panel.set_switch(panel.SW_ENEMY_ATK, False)
    reset_btn()
    S["B5_reset"] = snap(pid, addrs, n)

    keys = ["B0", "B1_E", "B2_W", "B3_summon", "B4_enemyatk", "B5_reset"]
    for a in addrs:
        print("\n== cand 0x%x ==" % a, flush=True)
        for k in keys:
            print("   %-12s %s" % (k, brief(S[k][a])))
        def d(k1, k2):
            v1, v2 = S[k1][a], S[k2][a]
            if None in v1 or None in v2:
                return None
            return max(abs(x - y) for x, y in zip(v1, v2))
        dd = {k: d("B0", k) for k in keys[1:]}
        print("   delta: " + "  ".join("%s=%s" % (k, "n/a" if v is None else "%.3f" % v)
                                      for k, v in dd.items()))
    outj = os.path.join(HERE, "..", ".cap", "multi_probe.json")
    json.dump({"pid": pid, "keys": keys,
               "snaps": {k: {hex(a): S[k][a] for a in addrs} for k in keys}},
              open(outj, "w"))
    print("\n[saved] .cap/multi_probe.json")
    act.close()


if __name__ == "__main__":
    main()
