# -*- coding: utf-8 -*-
"""验证 tf+0x10 → actor 这条反向指针，以及 actor+0x50 → tf 是否成立。

背景：prog/locate2.py 给出的 sig9 命中地址 hit 指向 KHTransform.m_displayPosition
九槽块（= tf + 0x20）。诊断发现 **tf + 0x10 处存着一个 KHPlayerActor 指针**，
但 tf 所在段里没有任何 u64 == tf（→ addr_live 的「先扫 tf 所在段」失效）。

本脚本回答三个问题：
  Q1 tf+0x10 是不是稳定指向 KHPlayerActor？
  Q2 actor+0x50 是否真的 == tf？（若否，说明 ACTOR_TF 偏移在 1.80.80.8 变了）
  Q3 actor 的完整字段（motion / collider / model / resID）能否读通？
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
MODELS = os.path.join(HERE, "..", "models")
sys.path.insert(0, RT)
sys.path.insert(0, HERE)

import addr_live as A   # noqa: E402

TF_SIG_OFF = 0x20
SC = float(1 << 32)


def main():
    d = json.load(open(os.path.join(MODELS, "transform.json"), "r", encoding="utf-8"))
    pid = int(d["pid"])
    print("[pid] %d" % pid, flush=True)
    for side, key in (("self", "self_t"), ("opp", "opp_t")):
        v = d.get(key)
        if not v:
            continue
        hit = int(v, 16) if isinstance(v, str) else int(v)
        tf = hit - TF_SIG_OFF
        print("\n=== %s  tf=%#x ===" % (side, tf), flush=True)
        print("  kname(tf) = %r" % (A.kname(pid, tf),))

        # Q1: tf+0x10 → ?
        for off in (0x08, 0x10, 0x18, 0x20):
            p = A.q64(pid, tf + off)
            nm = A.kname(pid, p) if p and 0x1000 < p < 0x800000000000 else None
            print("  q64(tf+%#04x) = %#x  kname=%r" % (off, p or 0, nm))

        actor = A.q64(pid, tf + 0x10) or 0
        if not (actor and 0x1000 < actor < 0x800000000000):
            print("  ✘ tf+0x10 不是合法指针")
            continue

        # Q2: actor + ACTOR_TF ?
        print("\n  --- Q2: actor=%#x 扫 0x00..0x400 找 == tf 的槽 ---" % actor)
        b = A.rd(pid, actor, 0x400)
        found = []
        if b:
            for k in range(0, len(b) - 7, 8):
                val = int.from_bytes(b[k:k + 8], "little", signed=False)
                if val == tf:
                    found.append(k)
        print("  == tf 的偏移：%s" % (["%#x" % k for k in found] or "无"))
        if b:
            for k in found:
                print("    actor+%#04x == tf  (addr_live.ACTOR_TF=%#x%s)"
                      % (k, A.ACTOR_TF, "  ✔ 一致" if k == A.ACTOR_TF else "  ✘ 不一致"))

        # Q3: actor 字段自证
        print("\n  --- Q3: actor 字段 ---")
        print("  kname(actor)          = %r" % (A.kname(pid, actor),))
        for nm, off in (("ACTOR_TF", A.ACTOR_TF), ("ACTOR_RESID", A.ACTOR_RESID),
                        ("ACTOR_MOTION", A.ACTOR_MOTION), ("ACTOR_COLLIDER", A.ACTOR_COLLIDER),
                        ("ACTOR_MODEL", A.ACTOR_MODEL), ("ACTOR_ACTION", A.ACTOR_ACTION),
                        ("ACTOR_MOVE", A.ACTOR_MOVE), ("ACTOR_AI", A.ACTOR_AI)):
            p = A.q64(pid, actor + off) or 0
            kn = A.kname(pid, p) if 0x1000 < p < 0x800000000000 else None
            print("  %-14s +%#05x = %#014x  kname=%r" % (nm, off, p, kn))

        mo = A.motion_of(pid, actor)
        print("  motion_of(actor)      = %r" % (mo,))
        sc = A.scene_of(pid, actor)
        print("  scene_of(actor)       = %#x" % (sc or 0))
        if sc:
            pm = A.q64(pid, sc + A.SCENE_PM) or 0
            print("  pm                    = %#x" % pm)
            if pm and pm > 0x1000:
                mn = A.q64(pid, pm + A.PM_MAIN) or 0
                lst = A.list_of(pid, A.q64(pid, pm + A.PM_LIST), cap=32)
                print("  mainPlayer            = %#x" % mn)
                print("  playerList n=%d        = %s" % (len(lst), ["%#x" % x for x in lst]))

        # 位置直读
        b2 = A.rd(pid, tf + 0x20, 0x20)
        if b2 and len(b2) >= 0x20:
            import struct as S
            x = S.unpack_from("<q", b2, 0x00)[0] / SC
            z = S.unpack_from("<q", b2, 0x10)[0] / SC
            print("  pos(tf+0x20)          = (%.4f, %.4f)" % (x, z))


if __name__ == "__main__":
    main()
