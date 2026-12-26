"""面板第二/三行按钮 = 让「敌人」使用这些动作（重大语义修正）

实测（2026-11-02）：
  - 面板「奥义」按下去 → **敌方**奥义点 4 → 0（我方不变）
  - 面板「技能一/二」「普攻」「通灵/秘卷/替身」同理，都是指挥敌人
  - 「改变敌人位置」把敌人传送到自机身边

所以这些按钮是「喂招/喂靶」工具，不是自己的动作；自己的动作走 HUD 右下按钮。
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P
import relaunch as R

RANGE = 0x8000


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def snap(base):
    n = RANGE // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def main():
    rec = S.load()
    if not rec or rec["pid"] != S.pid():
        rec = S.locate()
    ob = rec["opp_cur"] - 0x18
    sb = rec["self_cur"] - 0x18
    print("opp 0x%x  self 0x%x  范围 0x%X" % (ob, sb, RANGE))

    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)

    print("复位（敌方奥义点应满）…")
    R.tap(*P.HUD_RESET)
    time.sleep(1.3)
    P.summon_enemy()

    t0 = time.time()
    a = snap(ob)
    print("快照 A %.1fs" % (time.time() - t0))
    time.sleep(1.0)
    a2 = snap(ob)
    noise = {i for i in range(len(a)) if a[i] != a2[i]}
    print("静置噪声 %d" % len(noise))

    print("面板奥义（指挥敌人放大招，敌方奥义点 4→0）…")
    P.cast("奥义", wait_after=2.2)
    time.sleep(0.8)

    b = snap(ob)
    print("\n=== 变化（排除静置噪声）===")
    hits = []
    for i in range(len(b)):
        if i in noise or a2[i] == b[i]:
            continue
        x, y = i32(a2[i]), i32(b[i])
        hits.append((i * 4, x, y))
    # 优先打印「小整数」变化
    small = [h for h in hits if abs(h[1]) <= 8 and abs(h[2]) <= 8]
    print("小整数变化（奥义点候选）：")
    for off, x, y in small:
        mark = " ★★★ 4→0" if (x == 4 and y == 0) else ""
        print("  OPP +0x%05X  %d -> %d%s" % (off, x, y, mark))
    print("\n全部变化 %d 处（最多列 40）：" % len(hits))
    for off, x, y in hits[:40]:
        print("  +0x%05X  %12d -> %12d (Δ%+d)  f32 %g -> %g"
              % (off, x, y, y - x, f32(a2[off // 4]), f32(b[off // 4])))

    if small:
        print("\n同一偏移的 SELF 表读数：")
        for off, x, y in small:
            v = S.read_words([sb + off, ob + off], timeout=20)
            if len(v) == 2:
                print("  +0x%05X  self=%d  opp=%d" % (off, i32(v[0]), i32(v[1])))


if __name__ == "__main__":
    main()
