# -*- coding: utf-8 -*-
"""量「技能 A 放完之后，第几拍才能接着放技能 B 并把伤害打出来」。

## 为什么要这个（和 skill_unlock.py 的区别）

`skill_unlock.py` 量的是**摇杆**解锁拍数（`_atk_hold` 现在的依据）。
但 `_atk_hold` 挡住的不只是走位 —— 它让 `act_once()` 整拍返回 still，
连「下一招」都不许出。而格斗游戏普遍支持**输入缓冲 / 取消前摇**：
A 的收招动作里按 B，B 会在 A 结束的瞬间自动接上。
如果实测成立，`_atk_hold` 就只该管走位，不该管出手。

## ★ 第一版的错（必须记住，别再犯）

第一版判据是「按下 B 之后 0.20~1.60 s 内血量有任何下降」→ 恒为真。
根因：血量读数有**周期性噪声底**，每 0.25~0.30 s 掉 `0.0004`
（= 1242/3105960 原始值），`h < h0 - 1e-9` 完全拦不住它。
而真实一招的伤害是 0.015~0.12 量级。
→ 判据必须加**事件门限 `EV_MIN = 0.005`**（约真值的 1/3~1/8，噪声的 12 倍）。

## ★ 第二版加的「试次有效性」

如果 A 自己没打出伤害，整个试次都不能算数（可能没够着、朝向错、木桩已死）。
所以要求 A 的伤害 `>= 0.03`，否则重试，最多 3 次。
"""
import json
import io
import time

import nrt_hold as H
import nrtnet as NET
import panel as P
import htable as HT
import relaunch as R
import pos_live as PL

ACT = None
POLL = 0.05
DUR = 3.4
EV_MIN = 0.005      # 单次掉血事件的门限（噪声底 0.0004 的 12 倍）
A_MIN = 0.030       # A 自己必须打出这么多伤害，试次才有效


def hp_o():
    try:
        return HT.read_pair()[1]
    except Exception:
        return None


def walk_away_min():
    """离木桩 0.50~0.80（所有招都够得着，又不会互相顶开）。"""
    t0 = time.time()
    while time.time() - t0 < 6.0:
        st = PL.read()
        d = st.get("dist")
        me, them = st.get("self"), st.get("opp")
        if d is not None and 0.50 <= d <= 0.80:
            ACT.send("act1 8")
            return True
        if not me or not them:
            ACT.send("act1 8")
            return False
        dx = them[0] - me[0]
        if d is None or d > 0.80:
            ACT.send("act1 %d" % (2 if dx > 0 else 6))
        else:
            ACT.send("act1 %d" % (6 if dx > 0 else 2))
        time.sleep(0.14)
    ACT.send("act1 8")
    return False


def face_enemy():
    st = PL.read()
    me, them = st.get("self"), st.get("opp")
    if not me or not them:
        return
    ACT.send("act1 %d" % (2 if them[0] >= me[0] else 6))
    time.sleep(0.15)
    ACT.send("act1 8")
    time.sleep(0.08)


def fresh_dummy():
    """★ 每次试次前必须复位：一轮下来木桩会被打死，
    死后 hp_o 恒 0，测出来的全是 0.0000（第二版实测：除第一组外
    全部 valid=False）。"""
    R.tap(1024, 88)
    time.sleep(1.3)
    try:
        P.summon_enemy()
    except Exception:
        pass
    time.sleep(0.7)


def trial(a_idx, b_idx, delay):
    fresh_dummy()
    walk_away_min()
    face_enemy()
    time.sleep(0.22)
    h0 = hp_o()
    if h0 is None:
        return None
    t0 = time.time()
    ev = []
    H.press(ACT, a_idx)
    tB = None
    for k in range(int(DUR / POLL)):
        if k == delay:
            H.press(ACT, b_idx)
            tB = time.time() - t0
        time.sleep(POLL)
        h = hp_o()
        if h is not None and h0 - h >= EV_MIN:
            ev.append((round(time.time() - t0, 2), round(h0 - h, 4)))
            h0 = h
    ACT.send("act1 8")
    time.sleep(0.35)
    a_dmg = sum(e[1] for e in ev if e[0] <= (tB or 99) + 0.20)
    b_dmg = sum(e[1] for e in ev if tB is not None and tB + 0.20 < e[0] <= tB + 1.60)
    return {"delay": delay, "tB": round(tB, 2) if tB is not None else None,
            "ev": ev, "a_dmg": round(a_dmg, 4), "b_dmg": round(b_dmg, 4),
            "valid": a_dmg >= A_MIN, "b_hit": b_dmg >= EV_MIN}


def main():
    global ACT
    P.set_switch(P.SW_INF_FIRE, True)      # ★ 与 CD 无关的量，必须开无尽火力
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    ACT = NET.ActClient()
    out = {}
    try:
        R.tap(1024, 88)
        time.sleep(1.5)
        P.summon_enemy()
        time.sleep(0.9)
        pairs = [(10, 12, "skill1->skill3"), (10, 21, "skill1->c3a"),
                 (12, 21, "skill3->c3a"), (10, 17, "skill1->c1a")]
        delays = [0, 2, 4, 8]
        for a1, b1, nm in pairs:
            res = []
            for d in delays:
                r = None
                for _try in range(3):
                    r = trial(a1, b1, d)
                    if r and r["valid"]:
                        break
                    time.sleep(0.4)
                if r:
                    res.append(r)
                    print("  %-16s delay=%-2d valid=%-5s A=%.4f B=%.4f ev=%s"
                          % (nm, d, r["valid"], r["a_dmg"], r["b_dmg"], r["ev"]))
                time.sleep(0.2)
            out[nm] = res
            ok = sorted(set(x["delay"] for x in res if x["valid"] and x["b_hit"]))
            print("  => %s  B 真出伤害的 delay = %s" % (nm, ok))
        io.open("../models/skill_chain.json", "w", encoding="utf-8").write(
            json.dumps(out, ensure_ascii=False, indent=1))
        print("saved ../models/skill_chain.json")
    finally:
        try:
            ACT.close()
        except Exception:
            pass


main()
