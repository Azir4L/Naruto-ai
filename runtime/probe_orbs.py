"""找奥义点（0..4）—— 用「每次命中 +1」这个单调增量当指纹

规则（用户确认）：
  - 命中对手 +1 奥义点，上限 4
  - 放奥义清空奥义点
  - 替身消耗 1 奥义点，且只能在受击时释放

做法：连续用 HUD 技能命中，每次命中后读整张 self 表，找「刚好 +1、上限 4」的列，
      再放奥义看它是否归零。

    py probe_orbs.py 8        连打 8 次
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P
import relaunch as R

RANGE = 0x2000
HUD_SKILLS = [P.HUD_SKILL3, P.HUD_SKILL1, P.HUD_SKILL2]


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def snap(base):
    n = RANGE // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def hp_pair(rec):
    v = S.read_words([rec["self_cur"], rec["self_max"],
                      rec["opp_cur"], rec["opp_max"]], timeout=20)
    if len(v) < 4:
        return None
    return (S.sgn(v[2]) / (S.sgn(v[3]) or 1), S.sgn(v[0]) / (S.sgn(v[1]) or 1))


def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    print("self base 0x%x" % sb)

    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    R.tap(*P.HUD_RESET)
    time.sleep(1.0)
    P.summon_enemy()

    snaps = []
    hps = []
    snaps.append(snap(sb))
    hps.append(hp_pair(rec))
    print("基线 opp=%.4f" % hps[0][0])

    for i in range(rounds):
        if hps[-1][0] < 0.15:
            print("  对手快死了，复位重新召唤")
            R.tap(*P.HUD_RESET)
            time.sleep(1.0)
            P.summon_enemy()
        btn = HUD_SKILLS[i % len(HUD_SKILLS)]
        R.tap(*btn)
        time.sleep(0.95)
        snaps.append(snap(sb))
        hps.append(hp_pair(rec))
        print("  %2d  opp=%.4f  self=%.4f" % (i + 1, hps[-1][0], hps[-1][1]))

    n = len(snaps[0])
    print("\n=== 候选列（值在 0..4、且曾递增）===")
    found = []
    for i in range(n):
        col = [i32(s[i]) for s in snaps]
        if max(col) > 6 or min(col) < 0:
            continue
        if max(col) == min(col):
            continue
        inc = any(col[k + 1] == col[k] + 1 for k in range(len(col) - 1))
        if not inc:
            continue
        found.append((i * 4, col))
        print("  +0x%04X  %s" % (i * 4, " → ".join(str(x) for x in col)))

    print("\n=== 小浮点候选（0..4，曾变化）===")
    for i in range(n):
        col = [f32(s[i]) for s in snaps]
        if any(abs(x) > 6 for x in col):
            continue
        if max(col) == min(col):
            continue
        print("  +0x%04X  %s" % (i * 4, " → ".join("%.4f" % x for x in col)))

    if not found:
        print("\n(没有 0..4 递增列 —— 奥义点可能不在 fighter 表前 0x2000，或在别的对象里)")
        return

    print("\n=== 放奥义验证 ===")
    before = found[0][1][-1]
    R.tap(*P.HUD_SKILL3)
    time.sleep(1.4)
    after_snap = snap(sb)
    for off, col in found:
        v = i32(after_snap[off // 4])
        print("  +0x%04X  %d -> %d  %s" % (off, col[-1], v, "★归零" if v == 0 else ""))


if __name__ == "__main__":
    main()
