# -*- coding: utf-8 -*-
"""量「技能放完之后第几拍摇杆才真正推动角色」（后摇/硬直时长）。

## 为什么要这个数

`autoplay.py` 在放完技能后强制 still 若干拍（`_atk_hold = {"skill2":9,
"c1c2":6, "c2a":6}.get(sk, 5)`），理由是「前摇硬直期间发方向键会打断技能」。
但 `hold_probe.py` 已经证明「技能后立刻走位完全不取消伤害」（8 个技能
delay 0~12 全命中），所以那几拍 still 唯一的代价是**决策频率**：
still 那拍什么都做不了，连下一招都开始不了。拍数是拍脑袋定的，得实测。

## 测量原理（反向推法）

面朝 **东（+x）** 放技能 → 冲刺型技能必然往东冲；**同一拍立刻按住摇杆朝西**。
于是 x 的时间曲线分两段：

    · 摇杆被锁：x 只受技能影响（往东升，或不动）
    · 摇杆生效：x 开始以「满速」往西掉（实测满速 ≈ 0.52 身位/拍）

判据：**逐拍增量 ≤ -0.30** 的第一拍 = 摇杆已解锁并在全速推动。
用「逐拍增量」而不是「相对峰值回落」是因为后者对不冲刺的技能（skill2）
根本没有峰值可用；而满速西移对两者都成立。

## 两个必须遵守的操作细节

1. 每次起手先 `walk_to(0)`：冲刺技能会把我带到 +x 墙（x=+7.74），
   从中间出发才有 7 个身位可走。
2. 结束必须发 `act1 8` 松摇杆，否则下一次测量一开始就已经在推了。
3. **开无尽火力**（`SW_INF_FIRE`）：否则每测一发要等 12 s CD，
   12 个招 × 3 次重复要 7 分钟以上，而且 CD 期间测出来的是 still。
"""
import io
import json
import time

import nrt_hold as H
import nrtnet as NET
import panel as P
import pos_live as PL
import relaunch as R

EAST, WEST = 2, 6
FULL = -0.30      # 满速西移的判据（实测 -0.48 ~ -0.58）
TICKS = 16
ACT = None


def walk_to(xt, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        x = PL.read()["self"][0]
        if abs(x - xt) < 0.5:
            break
        ACT.send("act1 %d" % (EAST if x < xt else WEST))
        time.sleep(0.18)
    ACT.send("act1 8")
    time.sleep(0.12)


def face_east():
    """决定冲刺方向的是最后一次方向键。"""
    ACT.send("act1 %d" % EAST)
    time.sleep(0.16)
    ACT.send("act1 8")
    time.sleep(0.10)


def one(idx, name, nrep=3):
    out = []
    for _ in range(nrep):
        walk_to(0.0)
        time.sleep(0.30)
        face_east()
        x0 = PL.read()["self"][0]
        H.press(ACT, idx)
        ACT.send("act1 %d" % WEST)          # 立刻反推
        trace = []
        for _k in range(TICKS):
            time.sleep(0.10)
            trace.append(round(PL.read()["self"][0] - x0, 3))
        ACT.send("act1 8")
        d = [round(trace[0], 3)] + [round(trace[i] - trace[i - 1], 3)
                                    for i in range(1, len(trace))]
        unlock = None
        for k, v in enumerate(d):
            if v <= FULL:
                unlock = k
                break
        out.append(unlock)
        print("  %-7s unlock=%-4s x=%s" % (name, unlock, trace))
        print("  %-7s         dx=%s" % ("", d))
        time.sleep(0.35)
    oks = [u for u in out if u is not None]
    return (min(oks) if oks else None), out


def main():
    global ACT
    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    ACT = NET.ActClient()
    res = {}
    try:
        R.tap(1024, 88)
        time.sleep(1.4)
        P.summon_enemy()
        time.sleep(0.9)
        for idx, nm in [(9, "attack"),
                        (10, "skill1"), (11, "skill2"), (12, "skill3"),
                        (17, "c1a"), (18, "c1c2"), (20, "c2a"), (21, "c3a"),
                        (22, "ult_a"), (24, "ult_c"),
                        (25, "c1La"), (26, "c3La")]:
            u, raw = one(idx, nm)
            res[nm] = {"unlock": u, "reps": raw}
            print("  => %s unlock=%s" % (nm, u))
        print("=== 汇总（解锁拍，越小越快能动）===")
        for k, v in res.items():
            print("%-8s %s" % (k, v["unlock"]))
        io.open("../models/skill_unlock.json", "w", encoding="utf-8").write(
            json.dumps(res, ensure_ascii=False, indent=1))
        print("saved ../models/skill_unlock.json")
    finally:
        try:
            ACT.close()
        except Exception:
            pass


main()
