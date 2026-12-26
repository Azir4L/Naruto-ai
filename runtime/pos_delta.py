"""pos_delta.py —— 用「传送落点」当外部真值，测出我方每一步的真实位移矢量

核心洞察（本轮新发现）
----------------------
面板「改变敌人位置」把对手瞬移到我方身边，实测落点是 **(-0.767, -0.751, 4.049)**
（不是复位时的 (4.0,-2.0,2.8)）。19 个稳定副本里 14 个跟着变、5 个不变 →
说明这批地址确实是「活的敌人 Transform」。

于是有了第一种**独立于按键的外部真值**：

    走一步 → 再传送一次 → 落点变化量 ΔP = 我方的真实位移矢量

这比之前所有判据都强：以前只能判「动没动」（布尔），特效/计时器/基向量全能满足；
现在有**精确的位移矢量**（方向 + 非整数幅度），基向量（|d|=1.000）直接被幅度排除。

本脚本只做测量（不扫内存），一轮约 15 s，可反复跑。

用法
    py pos_delta.py              # 8 向各测一次
    py pos_delta.py --n 2        # 重复 2 轮看稳定性
"""
import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import nrtnet           # noqa: E402
import nrt_stick as S   # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_delta.json")
OPP = 0x780dc780ed18     # 精度档 -2.009 那组（连读稳定且跟着传送变）
T_RESET = (1024, 88)
NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def rd3(rd, a):
    import struct
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def teleport(R):
    import panel as P
    P.summon_enemy()
    time.sleep(0.9)


def main():
    import relaunch as R
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)

    print("[delta] pid=%s  opp=%#x  当前 %s" % (N.pid(), OPP, rd3(rd, OPP)))
    print("[delta] 单击复位 → 敌人回出生点")
    R.tap(*T_RESET)
    time.sleep(1.8)
    print("[delta]   复位后 %s" % (rd3(rd, OPP),))

    teleport(R)
    base = rd3(rd, OPP)
    print("[delta] 首次传送落点 P0 = %s" % (tuple(round(v, 3) for v in base),))

    rows = []
    for nm, ix in [(NAMES[i], i) for i in (0, 2, 4, 6)]:
        cur = rd3(rd, OPP)
        S.move_dir(act, ix, hold=1.2)
        time.sleep(0.45)
        teleport(R)
        nxt = rd3(rd, OPP)
        if not (cur and nxt):
            print("  %-2s 读失败" % nm)
            continue
        dx, dz = nxt[0] - cur[0], nxt[2] - cur[2]
        d = math.hypot(dx, dz)
        ang = math.degrees(math.atan2(dx, -dz)) % 360
        rows.append(dict(dir=nm, idx=ix, dx=round(dx, 4), dz=round(dz, 4),
                         d=round(d, 4), ang=round(ang, 1), y=round(nxt[1], 4)))
        print("  %-2s  dx=%+.4f dz=%+.4f  |d|=%.4f  ang=%6.1f°  y=%.4f"
              % (nm, dx, dz, d, ang, nxt[1]))

    print("\n[delta] 理论角 N=0 / E=90 / S=180 / W=270")
    for r in rows:
        base_ang = {"N": 0.0, "E": 90.0, "S": 180.0, "W": 270.0}[r["dir"]]
        e = (r["ang"] - base_ang + 180) % 360 - 180
        print("  %-2s 实测 %6.1f°  偏差 %+6.1f°  幅度 %.4f"
              % (r["dir"], r["ang"], e, r["d"]))

    json.dump(dict(opp=hex(OPP), p0=[round(v, 4) for v in base],
                   pid=int(N.pid()), t=time.time(), rows=rows),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[delta] 写入 %s" % CACHE)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.parse_args()
    sys.exit(main())
