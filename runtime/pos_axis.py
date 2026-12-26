# -*- coding: utf-8 -*-
"""八向位移标定：确定 buffer 坐标 (x,y,z) 与真实地面平面的关系。

已确认：
  · self = 0x780dc780f180（三副本 A1/A2/A3 同值），opp = 0x780dc780ed18
  · 二者都是 24 字节记录里的 [*, *, x, y, z, *]
  · 站姿恒有 y - z = -4.6205（地面法线在 buffer 里是 (0,1,-1)/√2）
  · 横向轴干干净净只有 x（Δy=Δz=0）

本脚本：从复位后的固定点出发，每个方向按 0.80 s 再反向按 0.80 s 回来，
        得到 8 个位移矢量 + 回程误差，用来拟合并确定地面距离公式。
"""
import time
import struct
import math
import json
import os
import sys

import nrtread
import nrtnet
import nrt_stick as S
import relaunch as R
import panel as P

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "pos_axis.json")

SELF = 0x780dc780f180
OPP = 0x780dc780ed18
HOLD = 0.80
SETTLE = 0.45
DIRS = [("N", 0), ("NE", 1), ("E", 2), ("SE", 3), ("S", 4), ("SW", 5), ("W", 6), ("NW", 7)]
OPP_OF = {0: 4, 4: 0, 2: 6, 6: 2, 1: 5, 5: 1, 3: 7, 7: 3}


def r3(rd, a):
    b = rd.block_bin(a, 12)
    return struct.unpack("<3f", b[:12])


def d3(a, b):
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2])


def norm(v):
    return math.sqrt(sum(x * x for x in v))


def main():
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[axis] pid=%s  hold=%.2fs" % (rd.pid(), HOLD))

    print("[axis] 长按复位（我方也回出生点），等入场动画 9 s")
    R.su("input swipe 1024 88 1024 88 1600")
    time.sleep(9.0)
    home = r3(rd, SELF)
    print("[axis] 出生点 = (%.3f, %.3f, %.3f)   y-z = %+.4f"
          % (home[0], home[1], home[2], home[1] - home[2]))

    rows = []
    for nm, di in DIRS:
        p0 = r3(rd, SELF)
        S.move_dir(act, di, hold=HOLD)
        time.sleep(SETTLE)
        p1 = r3(rd, SELF)
        S.move_dir(act, OPP_OF[di], hold=HOLD)
        time.sleep(SETTLE)
        p2 = r3(rd, SELF)
        v = d3(p0, p1)
        back = d3(p1, p2)
        res = d3(p0, p2)
        rows.append(dict(name=nm, dir=di, p0=p0, p1=p1, v=v, back=back,
                         resid=list(res), mag=norm(v)))
        print("  %-2s Δ=(%+7.3f,%+7.3f,%+7.3f) |Δ|=%.3f   回程残差 |%.3f|"
              % (nm, v[0], v[1], v[2], norm(v), norm(res)))

    # 每个方向里 y 与 z 的变化量是否等量
    print()
    print("  方向  |dy|/|dz|   dz/dy    纯 x?   ")
    for r in rows:
        v = r["v"]
        if abs(v[2]) > 1e-6:
            ratio = abs(v[1]) / abs(v[2])
        else:
            ratio = float("inf")
        pure = abs(v[1]) < 1e-6 and abs(v[2]) < 1e-6
        print("  %-3s %9.4f %9.4f    %s" % (r["name"], ratio,
                                            (v[2] / v[1]) if abs(v[1]) > 1e-6 else float("nan"),
                                            "YES" if pure else ""))

    # 地面距离：三种候选公式的「8 向等速性」检验
    print()
    print("  用 8 个方向的 |Δ| 检验各公式的等速性（越集中越好）")
    def spread(f):
        vals = [f(r["v"]) for r in rows]
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((x - m) ** 2 for x in vals) / len(vals))
        return m, sd, sd / m if m else 0

    cands = {
        "sqrt(dx2+dy2+dz2)": lambda v: math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2),
        "sqrt(dx2+dz2)": lambda v: math.sqrt(v[0] ** 2 + v[2] ** 2),
        "sqrt(dx2+((dy+dz)/2)^2)": lambda v: math.sqrt(v[0] ** 2 + ((v[1] + v[2]) / 2) ** 2),
        "sqrt(dx2+((dy+dz)/sqrt2)^2)": lambda v: math.sqrt(v[0] ** 2 + ((v[1] + v[2]) / math.sqrt(2)) ** 2),
        "|dz| 单轴": lambda v: abs(v[2]),
    }
    for k, f in cands.items():
        m, sd, cv = spread(f)
        print("    %-30s mean=%.4f sd=%.4f cv=%.3f" % (k, m, sd, cv))

    json.dump(dict(pid=int(rd.pid()), t=time.time(), hold=HOLD,
                   self_addr=hex(SELF), opp_addr=hex(OPP),
                   home=list(home), rows=rows),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n[axis] 写入 %s" % OUT)


if __name__ == "__main__":
    main()
