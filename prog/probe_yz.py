# -*- coding: utf-8 -*-
"""验证 9 槽结构里 slot1 / slot2 是否对应旧约定的 (x, y, z)。

判定目标：起跳/击飞时 slot1 与 slot2 应该分叉（旧 float32 约定 y=(v+h)/sqrt2,
z=(v-h)/sqrt2，落地时 y==z）。若它们始终相等，说明这一对是同一轴的两份拷贝，
需要另找高度轴。

用法：
    cd runtime && py -u ../prog/probe_yz.py [--sec 6] [--act attack]
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)

import nrtread
import tf_dd
import nrtnet


def slots_fast(rd, addr, n=9):
    ws = []
    for k in range(n):
        base = addr + k * 16
        ws.append(base + 4)
        ws.append(base)
    v = rd.read_i32(ws)
    out = []
    for k in range(n):
        hi, lo = v[2 * k], v[2 * k + 1] & 0xFFFFFFFF
        out.append(hi + lo / 4294967296.0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sec", type=float, default=6.0)
    ap.add_argument("--act", default="attack")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    st, ot = tf_dd.addrs()
    print("[addr] self=%s opp=%s" % (hex(st), hex(ot)))

    act = nrtnet.ActClient()
    rows = []
    t0 = time.time()
    sent = 0
    while time.time() - t0 < a.sec:
        s = slots_fast(rd, st)
        o = slots_fast(rd, ot)
        rows.append((time.time() - t0, s, o))
        # 前 1 秒空转做基线，之后每 0.6s 打一次
        el = time.time() - t0
        if el > 1.0 and sent < 6 and (el - 1.0) % 0.6 < 0.05:
            try:
                act.send("act1 9" if a.act == "attack" else "act1 12")
                sent += 1
            except Exception:
                pass
        time.sleep(0.02)

    print("\n=== SELF 9 slots (值槽) ===")
    print("  t     s0      s1      s2      s3      s4      s5      s6      s7      s8")
    for el, s, o in rows[:: max(1, len(rows) // 30)]:
        print("  %5.2f %s" % (el, " ".join("%7.3f" % x for x in s)))
    d12 = [abs(s[1] - s[2]) for _, s, _ in rows]
    print("\n[SELF] |slot1-slot2| max=%.4f  mean=%.4f" % (max(d12), sum(d12) / len(d12)))
    d12o = [abs(o[1] - o[2]) for _, _, o in rows]
    print("[OPP ] |slot1-slot2| max=%.4f  mean=%.4f" % (max(d12o), sum(d12o) / len(d12o)))
    print("\n[ok] 若 max 明显大于 mean，说明这对是 (y,z) 且中途分叉（有高度）")


if __name__ == "__main__":
    main()
