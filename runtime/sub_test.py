#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sub_test.py —— 量「替身」（action 13）到底做了什么、代价多少、CD 多长。

## 为什么必须单独量

替身是**唯一的防御动作**（`nrt_actions.DEFENSE = {13}`），但它不像攻击招
那样「打中就掉血」，所以：
  * 它不在任何 DPS 排序里 → 采集器一次都没选过它（全量语料 sub 样本 = 0）
  * 它是否生效无法用血量判断

本脚本用三个可观测量代替「掉血」：
  1. **奥义点**（`orb_mem.get()`）—— 官方数值：替身消耗 1 点
  2. **位置**（`pos_live.read()`）—— 替身是位移/脱身技，应产生瞬移
  3. **能不能连续放**（间隔扫描）—— 得到真实 CD

用法：
    py sub_test.py               # 默认 3 次，间隔 1s / 6s / 16s
    py sub_test.py --gaps 1,6,16 --reps 2
"""
import argparse
import sys
import time

sys.path.insert(0, ".")

import nrtread
import pos_live as PM
import orb_mem
import panel as P


def snap():
    st = PM.read()
    try:
        o = orb_mem.get()
    except Exception:
        o = None
    return {"pos": st["self"], "orbs": o}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaps", default="1.0,6.0,16.0")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--act", type=int, default=13)
    ap.add_argument("--hold", type=float, default=1.2)
    a = ap.parse_args()

    import nrtnet
    act = nrtnet.ActClient()
    nrtread.open_reader()

    # 先把可能干扰的开关设好：关敌人攻击、开禁止回复
    try:
        P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
        P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    except Exception as e:
        print("[sub] 开关设置失败（不致命）: %s" % e)

    gaps = [float(x) for x in a.gaps.split(",") if x.strip()]
    print("[sub] 目标 action=%d（substitute），间隔 %s，每组 %d 次" % (a.act, gaps, a.reps))

    for gap in gaps:
        print("\n=== 间隔 %.1f s ===" % gap)
        for r in range(a.reps):
            b = snap()
            act.send("act1 %d" % a.act)
            time.sleep(a.hold)
            af = snap()
            dpos = None
            if b["pos"] and af["pos"]:
                du = af["pos"][0] - b["pos"][0]
                dv = ((af["pos"][1] - b["pos"][1]) + (af["pos"][2] - b["pos"][2])) / 1.41421356
                dpos = (du * du + dv * dv) ** 0.5
            dorb = None
            if b["orbs"] is not None and af["orbs"] is not None:
                dorb = af["orbs"] - b["orbs"]
            print("  #%d  orbs %s→%s (%s)   pos %s→%s  地面位移 %s"
                  % (r, b["orbs"], af["orbs"],
                     ("%+d" % dorb) if dorb is not None else "?",
                     tuple(round(x, 2) for x in b["pos"]) if b["pos"] else None,
                     tuple(round(x, 2) for x in af["pos"]) if af["pos"] else None,
                     round(dpos, 3) if dpos is not None else "?"))
            time.sleep(gap)

    act.close()
    print("\n[sub] 完成。判读：")
    print("  · orbs 减少 = 替身消耗生效（官方 1 点）")
    print("  · 地面位移 > 1.0 = 替身是瞬移/脱身；≈0 = 只是姿态")
    print("  · 小间隔不生效、大间隔生效的那个拐点 = 真实 CD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
