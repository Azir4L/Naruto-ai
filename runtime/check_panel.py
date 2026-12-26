"""验证 panel.py 的按钮坐标：点「普攻 / 技能一 / 技能二 / 奥义」后是否真掉血

用法：py check_panel.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P


def hp():
    rec = S.load()
    v = S.read_words([rec["opp_cur"], rec["opp_max"],
                      rec["self_cur"], rec["self_max"]], timeout=20)
    if len(v) < 4:
        return None
    return (S.sgn(v[2]) / (S.sgn(v[3]) or 1), S.sgn(v[0]) / (S.sgn(v[1]) or 1))


def main():
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
    for name in ("普攻", "技能一", "技能二", "奥义"):
        # 每轮先复位到满血，避免血条差异影响判定
        import relaunch as R
        R.tap(*P.HUD_RESET)
        import time
        time.sleep(0.9)
        P.summon_enemy()
        a = hp()
        P.cast(name, wait_after=1.0)
        import time as t2
        t2.sleep(0.4)
        b = hp()
        print("%-4s self %.4f -> %.4f   opp %.4f -> %.4f   oppΔ%+.4f"
              % (name, a[0], b[0], a[1], b[1], b[1] - a[1]))


if __name__ == "__main__":
    main()
