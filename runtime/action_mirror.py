# -*- coding: utf-8 -*-
"""`action_mirror`：游戏自己记录的「刚执行了什么动作」。

来源（`docs/HITBOX_CD_STATUS.md` 第六节实测）：
    PlayerModel +0x5a0 = (prevActionID << 32) | curActionID
    PlayerModel +0x5b0 = (1 << 32) | curActionID
每发一招都会写入，与 `models/action_ids.json` 的标定一致
（skill1=38 / skill2=37 / skill3=39 / scroll=40 / summon=41 / attack 类=4）。

**用途**：审计「我下发的动作，游戏是否真的执行了」。
采集器现在只能靠「伤害归因」间接猜，这个字段是游戏自己的记账。

**局限（必须记住）**：
  · 只能区分到 actionID 粒度，`attack / c1a / c2a / c3a` 全是 4，
    `skill1` 与 `extra` 都是 38，`skill3` 与 `c3c2` 都是 39
    → **不能替代 27 维动作标签**，只能做「是否执行」的校验。
  · 是池化写入，下一次动作会覆盖；采样间隔必须小于两个动作的间隔。
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import action_mem as AM        # noqa: E402
import il2obj as IO            # noqa: E402

ACTOR_MODEL = 0x388
MODEL_MIRROR = 0x5A0
MODEL_MIRROR2 = 0x5B0

# actionID -> 我们这边的代表名（用于打印/审计）
AID_NAME = {
    0: "idle", 4: "attack类(c1a/c2a/c3a 也是 4)", 6: "behurt",
    37: "skill2", 38: "skill1/extra", 39: "skill3/c3c2",
    40: "scroll", 41: "summon", 45: "?45", 46: "?46",
}

# 我们 27 维动作 -> 期望的 actionID 集合（None = 不检查）
EXPECT = {
    9: {4},            # attack
    10: {4, 38},       # skill1（有时先落一个 4）
    11: {4, 37},       # skill2
    12: {4, 39},       # skill3（实测 39 之后还会落一个 4 = 收招）
    13: {4},           # substitute（站着按无效，落 4）
    14: {4},           # extra（实测落 4，不是 38 —— 先前假定错了）
    15: {4, 41},       # summon
    16: {40},          # scroll
    17: {4, 38},       # c1a（实测落 38，因为它是「一技能短→普攻」的串联）
    19: {4}, 21: {4},  # c2a / c3a
    18: {4, 37},       # c1c2（实测落 37 = 二技能）
    20: {4, 39},       # c3c2
    # ── 22..26 长按派生：都由「短按前置 + 长按后置」拼成，
    #    所以实测是前置的 aid + 后置的 aid，不是单一值。
    #    这里的期望集合只用于「有没有执行」的判定，不做语义映射。
    22: {4, 37, 38},   # ult_a = skill1 短 → skill2 长
    23: {4, 37},       # ult_b = skill2 长
    24: {4, 37, 39},   # ult_c = skill3 短 → skill2 长
    25: {4, 38},       # c1La  = skill1 短 → attack 长
    26: {4, 39},       # c3La  = skill3 短 → attack 长
}


def aid_name(aid):
    return AID_NAME.get(aid, "aid=%d" % aid)


def read(rd=None, actor=None):
    """返回 {'model','prev','cur','cur2','raw'}；读不到返回 None。"""
    own = rd is None
    if own:
        rd = AM.reader()
    try:
        if actor is None:
            acts = AM.actors()
            if not acts:
                return None
            actor = acts[1][0]          # ai=0 是我方
        pm = IO.ptr(rd, actor + ACTOR_MODEL)
        if not pm:
            return None
        q = IO.u64(rd, pm + MODEL_MIRROR)
        q2 = IO.u64(rd, pm + MODEL_MIRROR2)
        prev = (q >> 32) & 0xFFFFFFFF
        cur = q & 0xFFFFFFFF
        cur2 = q2 & 0xFFFFFFFF
        return {"model": pm, "prev": prev, "cur": cur, "cur2": cur2,
                "raw": (q, q2)}
    finally:
        if own:
            rd.close()


def wait_change(rd=None, timeout=1.5, hz=50.0):
    """等 cur 变化，返回 (cur, 等到的秒数)；超时返回 (None, timeout)。"""
    own = rd is None
    if own:
        rd = AM.reader()
    try:
        base = read(rd=rd)
        if not base:
            return None, 0.0
        b = base["cur"]
        t0 = time.time()
        step = 1.0 / max(1.0, hz)
        while time.time() - t0 < timeout:
            time.sleep(step)
            now = read(rd=rd)
            if now and now["cur"] != b:
                return now["cur"], time.time() - t0
        return None, timeout
    finally:
        if own:
            rd.close()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=float, default=0.0,
                    help="持续打印 N 秒")
    a = ap.parse_args()
    AM.reset()
    rd = AM.reader()
    acts = AM.actors(force=True)
    if not acts:
        print("没有 actor")
        return 2
    me = acts[1][0]
    print("[me] %#x" % me)
    if a.watch > 0:
        t0 = time.time()
        prev = None
        while time.time() - t0 < a.watch:
            r = read(rd=rd, actor=me)
            if r and (r["prev"], r["cur"]) != prev:
                print("  t=%5.2f  prev=%-2d(%s)  cur=%-2d(%s)"
                      % (time.time() - t0, r["prev"], aid_name(r["prev"]),
                         r["cur"], aid_name(r["cur"])))
                prev = (r["prev"], r["cur"])
            time.sleep(0.04)
        return 0
    r = read(rd=rd, actor=me)
    print("  model=%#x  prev=%d(%s)  cur=%d(%s)  raw=%s"
          % (r["model"], r["prev"], aid_name(r["prev"]),
             r["cur"], aid_name(r["cur"]), [hex(x) for x in r["raw"]]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
