"""阶段 2：纯内存闭环（不截图）

读血量 → 打一下就掉血 → 只靠内存判断，不再依赖 screencap。
验收：连跑 N 秒不崩，每次命中都能在内存里看到 opp.hp 下降，自己掉血也能读到。

    py nrt_battle.py 60        跑 60 秒
    py nrt_battle.py 60 --quiet
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import relaunch as R

SKILL1 = (2064, 1264)
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)
ATTACK = (2224, 1168)
PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
SUMMON = (1096, 496)

HP_FULL = S.HP_FULL
ROT = [SKILL1, SKILL3, SKILL2, SKILL1]


def summon():
    R.tap(*PANEL_OPEN)
    time.sleep(0.75)
    R.tap(*SUMMON)
    time.sleep(0.75)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.55)


def main():
    dur = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    quiet = "--quiet" in sys.argv
    rec = S.load()
    if not rec or rec.get("pid") != S.pid():
        rec = S.locate()
    if not rec:
        print("定位失败")
        return 1

    hp_addrs = [rec["self_cur"], rec["self_max"], rec["opp_cur"], rec["opp_max"]]

    def read_hp():
        v = S.read_words(hp_addrs, timeout=20)
        if len(v) < 4:
            return None
        s = S.sgn(v[0]) / (S.sgn(v[1]) or 1)
        o = S.sgn(v[2]) / (S.sgn(v[3]) or 1)
        return s, o

    t0 = time.time()
    n_read = 0
    n_fail = 0
    n_hit = 0
    dmg_total = 0.0
    last = read_hp()
    if not last:
        print("首次读取失败")
        return 1
    print("起点 self=%.4f opp=%.4f" % last)
    if last[1] > 0.98:
        summon()
        last = read_hp()
        print("召唤后 opp=%.4f" % last[1])

    i = 0
    while time.time() - t0 < dur:
        before = read_hp()
        if not before:
            n_fail += 1
            time.sleep(0.2)
            continue
        n_read += 1
        # 对手快死了就复位重来
        if before[1] < 0.12:
            R.tap(1024, 88)
            time.sleep(0.9)
            summon()
            continue

        btn = ROT[i % len(ROT)]
        R.tap(*btn)
        i += 1
        time.sleep(0.62)

        after = read_hp()
        if not after:
            n_fail += 1
            continue
        n_read += 1
        dmg = before[1] - after[1]
        if dmg > 0.001:
            n_hit += 1
            dmg_total += dmg
            if not quiet:
                print("%5.1fs  %s  命中  opp %.4f -> %.4f  (-%.4f)  self=%.4f"
                      % (time.time() - t0, "S1" if btn == SKILL1 else
                         ("S2" if btn == SKILL2 else "S3"), before[1], after[1], dmg, after[0]))
        else:
            if not quiet:
                print("%5.1fs  %s  空    opp %.4f   self=%.4f"
                      % (time.time() - t0, "S1" if btn == SKILL1 else
                         ("S2" if btn == SKILL2 else "S3"), after[1], after[0]))
        if before[0] - after[0] > 0.001:
            print("        我被反击 -%.4f -> self=%.4f" % (before[0] - after[0], after[0]))

    el = time.time() - t0
    print("\n用时 %.0fs  读取 %d 次（失败 %d）  命中 %d  总伤害 %.4f  ≈%.1f 读/秒"
          % (el, n_read, n_fail, n_hit, dmg_total, n_read / el))
    return 0


if __name__ == "__main__":
    sys.exit(main())
