#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sub_orb_cost.py —— 在**关掉无尽火力**的前提下量替身到底扣不扣奥义点。

## 为什么必须单独做这件事

2026-11-06 采集 `sub2`/`sub3` 时 `INF_FIRE=True`（无尽火力），22 次替身里
`orbs` 全程 4→4。当时我把它解读成「奥义点不能当替身成功信号」，但用户
指出真正的原因是：**无尽火力下奥义点根本不消耗**，所以这条观测在该模式下
本来就无效 —— 不是「信号不好用」，是「信号被开关掐掉了」。

这个脚本把两种模式各测一遍，用对照组把结论钉死：
  · `--sw off`（正常模式）：替身应该扣 1 点（官方规则）
  · `--sw inf`（无尽火力）：替身大概率不扣点（用户观察）

判据同 `sub_reactive.py`：开「敌人攻击」让木桩打人，检测到掉血才按替身
（站着按是无效的，`sub_test.py` 已证 6/6 全 0）。

用法：
    py sub_orb_cost.py --sw off --tries 4
    py sub_orb_cost.py --sw inf --tries 4
"""
import argparse
import sys
import time

sys.path.insert(0, ".")

import htable
import orb_mem
import panel as P
import pos_live as PM


def snapshot():
    r = htable.read_pair()
    try:
        o = orb_mem.get()
    except Exception:
        o = None
    st = PM.read()
    return {"hp": (r[0] if r else None), "orbs": o, "pos": st["self"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sw", choices=("off", "inf"), default="off")
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--gap", type=float, default=1.4)
    ap.add_argument("--hit-tol", type=float, default=0.002)
    a = ap.parse_args()

    import nrtnet
    act = nrtnet.ActClient()

    print("[orb_cost] 无尽火力 = %s" % ("开" if a.sw == "inf" else "关"))
    try:
        P.set_switch(P.SW_INF_FIRE, a.sw == "inf", verbose=True)
        P.set_switch(P.SW_ENEMY_ATK, True, verbose=False)
        P.set_switch(P.SW_NO_REGEN, False, verbose=False)
    except Exception as e:
        print("[orb_cost] 开关失败: %s" % e)

    base = snapshot()
    print("[orb_cost] 基线 hp=%s orbs=%s" % (base["hp"], base["orbs"]))
    prev = base["hp"]
    done = 0
    t0 = time.time()
    while done < a.tries and time.time() - t0 < 150:
        time.sleep(0.12)
        cur = snapshot()
        if cur["hp"] is None:
            continue
        if prev is not None and cur["hp"] < prev - a.hit_tol:
            before = cur
            act.send("act1 13")
            time.sleep(0.5)
            after = snapshot()
            d = None
            if before["orbs"] is not None and after["orbs"] is not None:
                d = after["orbs"] - before["orbs"]
            done += 1
            print("  #%d hp %.4f→%.4f ｜ orbs %s→%s (%s)"
                  % (done, prev, cur["hp"], before["orbs"], after["orbs"],
                     ("%+d" % d) if d is not None else "?"))
            prev = after["hp"]
        elif cur["hp"] > (prev or 0):
            prev = cur["hp"]
        time.sleep(a.gap)

    try:
        P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
        P.set_switch(P.SW_NO_REGEN, True, verbose=False)
        P.set_switch(P.SW_INF_FIRE, True, verbose=False)   # 采集默认态恢复成开
    except Exception:
        pass
    act.close()
    print("[orb_cost] 完成 %d 次（模式=%s）" % (done, a.sw))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
