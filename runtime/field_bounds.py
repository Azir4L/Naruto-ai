"""field_bounds.py —— 实测战斗场地包围盒，写 models/field_bounds.json

为什么要做这件事
----------------
`nrt_env.py` 原来把世界坐标归一化写死成 `x/8.0 + 0.5`，隐含假设
「场地宽 16 身位、且 z 轴等价于地面纵深」。两条都不对：

  1. 实测场地 x 跨度是 15.30（-7.607 ~ +7.693），不是 16；
  2. 缓冲区里的 y/z 不是「高度/纵深」，而是同时混了高度与地面纵深 ——
     实测发现地面水平轴 = (0,1,1)/√2，高度轴 = (0,1,-1)/√2。
     所以地面平面坐标只有两个独立分量：
         u = x                      （横向）
         v = (y + z) / √2           （地面纵深）
     距离也要用 d = sqrt(Δu² + Δv²)，等价于 sqrt(Δx² + ((Δy+Δz)/√2)²)。

本脚本把 8 个方向各撞一次墙，记录 u/v 的极值，得到真实包围盒。
结果写 models/field_bounds.json，供 nrt_env 归一化使用。

用法
----
  py field_bounds.py                # 实测并写盘（约 2 分钟，会走满全场）
  py field_bounds.py --show         # 只打印已保存的包围盒
  py field_bounds.py --hold 3.0     # 每个方向按住时长（默认 3.0 s，够撞墙）
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_stick
import nrtread
import nrtnet

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "models", "field_bounds.json")
SQ2 = math.sqrt(2.0)

# 方向编号与 nrt_actions 一致：0=N 2=E 4=S 6=W
DIRS = [0, 2, 4, 6]
DIR_NAME = {0: "N", 2: "E", 4: "S", 6: "W"}


def uv(p):
    """把 (x,y,z) 换成地面平面坐标 (u=x, v=(y+z)/√2)。"""
    return float(p[0]), (float(p[1]) + float(p[2])) / SQ2


def walk(act, pos_live, direction, hold):
    """按住 direction 走 hold 秒（走到底就是撞墙），返回撞墙时的 (u,v,xyz)。"""
    nrt_stick.move_dir(act, direction, hold=hold, settle=0.30)
    time.sleep(0.15)
    st = pos_live.read()
    return st


def measure(hold=3.0, verbose=True):
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)
    import pos_live

    pts = []
    # 先 N/S 走到底再 E/W，避免一开始就贴墙导致某个方向没行程
    for d in [0, 4, 2, 6]:
        st = walk(act, pos_live, d, hold)
        s = st["self"]
        u, v = uv(s)
        pts.append((DIR_NAME[d], s, u, v))
        if verbose:
            print("[bounds] %s 撞墙 self=(%.3f,%.3f,%.3f)  u=%.3f  v=%.3f"
                  % (DIR_NAME[d], s[0], s[1], s[2], u, v))
        # 反向走回来一半，保证下一个方向有行程
        back = (d + 4) % 8
        nrt_stick.move_dir(act, back, hold=hold * 0.6, settle=0.25)

    us = [p[2] for p in pts]
    vs = [p[3] for p in pts]
    box = {
        "u_min": round(min(us), 4), "u_max": round(max(us), 4),
        "v_min": round(min(vs), 4), "v_max": round(max(vs), 4),
        "width": round(max(us) - min(us), 4),
        "depth": round(max(vs) - min(vs), 4),
        "samples": [{"dir": n, "self": list(s), "u": round(u, 4), "v": round(v, 4)}
                    for (n, s, u, v) in pts],
        "formula": "u = x; v = (y+z)/sqrt(2); d = sqrt(du^2 + dv^2)",
        "t": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    return box


def show():
    try:
        with open(OUT, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        print("[bounds] 没读到 %s: %r" % (OUT, e))
        return None
    print(json.dumps(d, ensure_ascii=False, indent=1))
    return d


def load():
    """给 nrt_env 用：读不到就返回 None（调用方退回保守默认）。"""
    try:
        with open(OUT, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hold", type=float, default=3.0)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    if a.show:
        show()
        return
    box = measure(hold=a.hold)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(box, f, ensure_ascii=False, indent=1)
    print("[bounds] 写入 %s" % OUT)
    print("       u: %.3f ~ %.3f  (宽 %.3f)" % (box["u_min"], box["u_max"], box["width"]))
    print("       v: %.3f ~ %.3f  (深 %.3f)" % (box["v_min"], box["v_max"], box["depth"]))


if __name__ == "__main__":
    main()
