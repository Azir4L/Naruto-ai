"""用「复位让敌人奥义点满」这个确定性事件找奥义点字段

用户实测规则：
  - 命中对手 +1 奥义点，上限 4；放奥义清空
  - **复位后敌人的奥义点会满（4）**
  - 替身消耗 1 奥义点，且只能受击时释放

所以：复位 → 快照（敌人 4 点）→ 等敌人放奥义 → 快照（敌人 0 点）
      「4 → 0 且中途稳定」的字段就是奥义点。找到后取同一偏移到 self 表 = 我方奥义点。

    py probe_orbs2.py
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
TSLIKE = set()  # 静置时也在变的偏移


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def snap(base, rng=RANGE):
    n = rng // 4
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
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    ob = rec["opp_cur"] - 0x18
    print("self 0x%x  opp 0x%x" % (sb, ob))

    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, True, verbose=False)

    print("复位（敌人奥义点应满 4）…")
    R.tap(*P.HUD_RESET)
    time.sleep(1.2)
    P.summon_enemy()

    a = snap(ob)
    # 静置对照：同样时长内本来就变的偏移（时间戳等）
    time.sleep(1.0)
    a2 = snap(ob)
    noise = {i for i in range(len(a)) if a[i] != a2[i]}
    print("静置噪声偏移 %d 个" % len(noise))

    print("等敌人放奥义（最多 25 秒，盯着我方血量）…")
    t0 = time.time()
    last = hp(rec)
    hit = False
    while time.time() - t0 < 25:
        cur = hp(rec)
        if cur and last and cur[1] - last[1] > 0.02:
            print("  我方被打 %.4f -> %.4f（%.1fs）" % (last[1], cur[1], time.time() - t0))
            hit = True
            break
        last = cur
        time.sleep(0.5)

    time.sleep(1.2)
    b = snap(ob)
    print("\n=== 敌人表：复位后 → 放奥义后 ===")
    cands = []
    for i in range(len(a)):
        if i in noise or a[i] == b[i]:
            continue
        x, y = i32(a[i]), i32(b[i])
        cands.append((i * 4, x, y))
    # 只报「小值」变化（奥义点 0..4）
    small = [c for c in cands if 0 <= c[1] <= 6 and 0 <= c[2] <= 6]
    for off, x, y in small:
        print("  +0x%04X  4→0 候选：%d -> %d %s"
              % (off, x, y, "★★" if x == 4 and y == 0 else ""))
    if not small:
        print("  无小值变化；其它变化：")
        for off, x, y in cands[:30]:
            print("  +0x%04X  %d -> %d" % (off, x, y))

    print("\n=== 同一偏移的 self 表值（并行读）===")
    for off, x, y in small:
        v = S.read_words([sb + off, ob + off], timeout=20)
        if len(v) == 2:
            print("  +0x%04X  self=%d  opp=%d" % (off, i32(v[0]), i32(v[1])))


if __name__ == "__main__":
    main()
