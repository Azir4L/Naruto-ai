"""大范围差分找「命中 +1」的奥义点字段（关掉无限火力后才有意义）

流程：
  关无限火力 → 复位 → 召唤 → 大范围快照 A → 静态对照 A' → 命中一次 → 快照 B
  打印所有「A→B 变化但 A→A' 不变」的偏移。

    py probe_orbs3.py           默认 0x8000
    py probe_orbs3.py 0x10000
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P
import relaunch as R

RANGE = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x8000


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def snap(base):
    n = RANGE // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def hp(rec):
    v = S.read_words([rec["self_cur"], rec["self_max"],
                      rec["opp_cur"], rec["opp_max"]], timeout=20)
    if len(v) < 4:
        return None
    return (S.sgn(v[2]) / (S.sgn(v[3]) or 1), S.sgn(v[0]) / (S.sgn(v[1]) or 1))


def main():
    rec = S.load()
    if not rec or rec["pid"] != S.pid():
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    ob = rec["opp_cur"] - 0x18
    print("范围 0x%X  self 0x%x  opp 0x%x" % (RANGE, sb, ob))

    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)

    R.tap(*P.HUD_RESET)
    time.sleep(1.1)
    P.summon_enemy()

    for tag, base in (("SELF", sb), ("OPP", ob)):
        print("\n===== %s =====" % tag)
        t0 = time.time()
        a = snap(base)
        print("  快照 A %.1fs" % (time.time() - t0))
        time.sleep(0.9)
        a2 = snap(base)
        noise = {i for i in range(len(a)) if a[i] != a2[i]}
        print("  静置噪声 %d 个偏移" % len(noise))

        h0 = hp(rec)
        R.tap(*P.HUD_SKILL1)
        time.sleep(1.0)
        h1 = hp(rec)
        print("  命中？ opp %.4f -> %.4f" % (h0[0], h1[0]))

        b = snap(base)
        changes = []
        for i in range(len(b)):
            if i in noise or a2[i] == b[i]:
                continue
            changes.append((i * 4, i32(a2[i]), i32(b[i])))
        print("  新增变化 %d 处：" % len(changes))
        for off, x, y in changes:
            d = y - x
            mark = " ★Δ+1" if d == 1 else ""
            print("    +0x%05X  %12d -> %12d (Δ%+d)%s" % (off, x, y, d, mark))


if __name__ == "__main__":
    main()
