#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sub_reactive.py —— 量替身在**被打中时**的真实效果与 CD。

## 上一版为什么全 0

`sub_test.py` 在木桩场里站着按 `act1 13`，位置和奥义点都没动 —— 不是按键坏
（`act1 13` → `nrt_btn_pos[4] = {1734,1288}` = SPACE 替身，同一刻按 D 能正常
移动，注入通道没坏），而是**替身是「被打中的瞬间」才能触发的反应技**。木桩
不打人，所以按了等于没按。

## 这一版的做法

1. 打开面板「敌人攻击」开关（`panel.SW_ENEMY_ATK`），让木桩主动打我们；
2. 轮询 `htable.read_pair()` 的我方血量；
3. 一旦检测到掉血（= 正在挨打 / 刚挨完），立刻 `act1 13`；
4. 观察三个可观测量：
   * 奥义点（`orb_mem.get()`）—— 官方：替身消耗 1 点
   * 位置（`pos_live.read()`）—— 替身应产生瞬移
   * 下一次挨打能否再替（间隔扫描）→ 真实 CD

判据：**只有「挨打时按」才消耗奥义点**；如果挨打时按也不消耗，说明这个版本
的替身是「自动触发 / 不耗资源」，那结论同样有价值。

用法：
    py sub_reactive.py                 # 默认 6 次尝试
    py sub_reactive.py --tries 10 --gap 2.0
"""
import argparse
import sys
import time

sys.path.insert(0, ".")

import htable
import orb_mem
import panel as P
import pos_live as PM


def state():
    r = htable.read_pair()
    hs = r[0] if r else None
    try:
        o = orb_mem.get()
    except Exception:
        o = None
    st = PM.read()
    return {"hp": hs, "orbs": o, "pos": st["self"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tries", type=int, default=6)
    ap.add_argument("--gap", type=float, default=1.6)
    ap.add_argument("--hit-tol", type=float, default=0.002)
    a = ap.parse_args()

    import nrtnet
    act = nrtnet.ActClient()

    print("[subR] 打开「敌人攻击」，关掉「禁止回复」让它能回血")
    try:
        P.set_switch(P.SW_ENEMY_ATK, True, verbose=True)
        P.set_switch(P.SW_NO_REGEN, False, verbose=False)
    except Exception as e:
        print("[subR] 开关失败: %s" % e)

    base = state()
    print("[subR] 基线 hp=%s orbs=%s pos=%s"
          % (base["hp"], base["orbs"],
             tuple(round(x, 2) for x in base["pos"]) if base["pos"] else None))

    prev_hp = base["hp"]
    done = 0
    t0 = time.time()
    while done < a.tries and time.time() - t0 < 180:
        time.sleep(0.12)
        cur = state()
        if cur["hp"] is None:
            continue
        if prev_hp is not None and cur["hp"] < prev_hp - a.hit_tol:
            # 刚挨打 → 立刻替身
            before = cur
            act.send("act1 13")
            time.sleep(0.45)
            after = state()
            d_orb = None
            if before["orbs"] is not None and after["orbs"] is not None:
                d_orb = after["orbs"] - before["orbs"]
            dpos = None
            if before["pos"] and after["pos"]:
                du = after["pos"][0] - before["pos"][0]
                dv = ((after["pos"][1] - before["pos"][1]) +
                      (after["pos"][2] - before["pos"][2])) / 1.41421356
                dpos = (du * du + dv * dv) ** 0.5
            done += 1
            print("  #%d 挨打 hp %.4f→%.4f ｜ 替身: orbs %s→%s(%s) 位移 %s"
                  % (done, prev_hp, cur["hp"], before["orbs"], after["orbs"],
                     ("%+d" % d_orb) if d_orb is not None else "?",
                     round(dpos, 3) if dpos is not None else "?"))
            prev_hp = after["hp"]
        else:
            if cur["hp"] > (prev_hp or 0):
                prev_hp = cur["hp"]   # 回血了，重置基线
        time.sleep(a.gap)

    try:
        P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
        P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    except Exception:
        pass
    act.close()
    print("[subR] 完成 %d 次尝试。判读：" % done)
    print("  · orbs 减 1 = 替身消耗生效（官方数值）")
    print("  · 位移明显 = 替身是瞬移脱身；位移≈0 = 只是无敌帧")
    print("  · 没挨打就按 → 什么都不发生（这正是之前全 0 的原因）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
