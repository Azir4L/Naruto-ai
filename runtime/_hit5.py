# -*- coding: utf-8 -*-
"""第五轮（决定性）：两件事各一次实验。

A. 判定框：木桩不发招 → `m_attackBoxes` 常驻 size=0。
   打开 `SW_ENEMY_ATK`（敌人会攻击）后再看 size 是否非 0，
   并把非 0 时的 `AttackBox.pos/size` 解成 Q32.32。

B. CD：`SkillModel` 里没有「剩余 CD」字样的字段，但 `PlayerModel` 有 40 条、
   `KHPlayerVKeyComponent` 有 17 条。**用「发一发技能，逐拍对比哪个字段变了」
   来定** —— 这比猜字段名可靠。

前提：木桩血量要能扛住（先关 no_regen 不行，保持禁止回复 ON）。
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import klass_index as KI      # noqa: E402
import il2obj as IO           # noqa: E402
import action_mem as AM       # noqa: E402

Q = 4294967296.0
LIST_ITEMS = 0x10
LIST_SIZE = 0x18
ARR_LEN = 0x18
ARR_DATA = 0x20
AB_POS = 0x10
AB_SIZE = 0x40


def q32(v):
    if v >= (1 << 63):
        v -= (1 << 64)
    return v / Q


def qvec(rd, obj, off):
    raw = rd.block_bin(obj + off, 48)
    qs = struct.unpack("<6q", raw)
    return tuple(q32(qs[i]) for i in (0, 2, 4))


def attack_boxes(rd, cc):
    lst = IO.ptr(rd, cc + 0x98)
    if not lst:
        return []
    items = IO.u64(rd, lst + LIST_ITEMS)
    size = IO.i32(rd, lst + LIST_SIZE)
    if not items or size <= 0 or not IO._readable(rd, items):
        return []
    out = []
    for i in range(min(size, 8)):
        p = IO.u64(rd, items + ARR_DATA + i * 8)
        if p and IO._readable(rd, p):
            out.append(p)
    return out


def snapshot(rd, addr, offs):
    """读一组 8 字节字段，返回 {off: u64}。"""
    out = {}
    for off in offs:
        try:
            out[off] = IO.u64(rd, addr + off)
        except Exception:
            out[off] = None
    return out


def diff(a, b):
    return [k for k in a if a[k] != b.get(k)]


def main():
    import panel as P
    import relaunch as R
    import nrtnet

    rd = KI.reader()
    acts = AM.actors(force=True)
    if len(acts) < 2:
        print("演员不足")
        return 2
    opp, me = acts[0][0], acts[1][0]
    cc_opp = IO.ptr(rd, opp + 0x2B0)
    print("[opp] actor=%#x collider=%#x" % (opp, cc_opp))

    # ---------------- A. 判定框 ----------------
    print("\n=== A. 打开敌方攻击，看 m_attackBoxes ===")
    try:
        P.set_switch(P.SW_ENEMY_ATK, True)
        print("  SW_ENEMY_ATK -> ON")
    except Exception as e:
        print("  开关失败:", e)
    R.tap(*P.HUD_RESET, wait=2.0)
    t0 = time.time()
    seen = 0
    for _ in range(60):
        time.sleep(0.12)
        boxes = attack_boxes(rd, cc_opp)
        if boxes:
            seen += 1
            p = boxes[0]
            c = qvec(rd, p, AB_POS)
            s = qvec(rd, p, AB_SIZE)
            print("   t=%.2f  n=%d  pos=(%7.3f,%7.3f,%7.3f) size=(%6.3f,%6.3f,%6.3f)"
                  % (time.time() - t0, len(boxes), c[0], c[1], c[2], s[0], s[1], s[2]))
    print("  7.2 s 内 attackBoxes 非空的拍数 = %d / 60" % seen)
    try:
        P.set_switch(P.SW_ENEMY_ATK, False)
    except Exception:
        pass

    # ---------------- B. CD ----------------
    print("\n=== B. 发 skill1，找「哪个字段在变」 ===")
    pm = IO.ptr(rd, me + 0x388)
    vk = IO.ptr(rd, me + 0x3A0)
    offs_pm = list(range(0x10, 0x9D0, 8))
    offs_vk = list(range(0x10, 0x200, 8))
    before_pm = snapshot(rd, pm, offs_pm)
    before_vk = snapshot(rd, vk, offs_vk)
    print("  记录完 baseline（pm %d 槽 / vk %d 槽），发 skill1"
          % (len(before_pm), len(before_vk)))

    act = nrtnet.ActClient()
    act.send("act1 10")
    time.sleep(0.9)
    after_pm = snapshot(rd, pm, offs_pm)
    after_vk = snapshot(rd, vk, offs_vk)
    act.close()

    dp = diff(before_pm, after_pm)
    dv = diff(before_vk, after_vk)
    print("  playerModel 变化槽 %d 个: %s" % (len(dp), ["0x%x" % o for o in dp[:12]]))
    for o in dp[:12]:
        print("     +0x%04x  %#x -> %#x" % (o, before_pm[o] or 0, after_pm[o] or 0))
    print("  vkeyCom 变化槽 %d 个: %s" % (len(dv), ["0x%x" % o for o in dv[:12]]))
    for o in dv[:12]:
        print("     +0x%04x  %#x -> %#x" % (o, before_vk[o] or 0, after_vk[o] or 0))

    # 把变化的槽映射回字段名
    for nm, kl, ch in (("PlayerModel", pm, dp), ("KHPlayerVKeyComponent", vk, dv)):
        fs = None
        for r in KI.recs(nm):
            fs = KI.fields(nm, klass=r["klass"], clean=True)
            break
        if not fs:
            continue
        m = {off: fn for off, fn in fs}
        print("\n  [%s] 有字段名落在变化槽上的：" % nm)
        for o in ch:
            base = o - (o % 8)
            for k in range(0, 16):
                if (base - k) in m:
                    print("     +0x%04x  %s" % (base - k, m[base - k]))
                    break
    return 0


if __name__ == "__main__":
    sys.exit(main())
