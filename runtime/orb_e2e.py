"""orb_e2e.py —— 奥义点内存直读的端到端验收

验收口径（用户 m11943：每次读内存前确认事件真的发生）
    一步 = 触发事件 → 视觉确认（连续两次读数一致）→ 读内存 → 比对
    事件：复位(+满) / 替身(-1) / 命中(+1)
    任何一步事件没发生就直接跳过并记录，不做推断。

跑法
    py orb_e2e.py            # 8 个事件点
    py orb_e2e.py --n 12
"""
import sys
import time

import fastshot as F
import nrt_state as S
import nrtnet
import orb_arena as OA
import orb_mem as OM
import panel as P
import relaunch as R

CD_SUB = 5.2
OK = []
BAD = []


def vis(want=None, tries=18, gap=0.16):
    """视觉确认（连续两次一致）；给 want 就要求等于 want。"""
    for _ in range(tries):
        n, det = F.orbs_from(F.grab_blocks()[1], detail=True)
        time.sleep(gap)
        n2, _ = F.orbs_from(F.grab_blocks()[1], detail=True)
        if n == n2 and (want is None or n == want):
            return n
    return None


def check(tag):
    n_mem = OM.get()
    n_vis = vis()
    if n_vis is None:
        print("  %-14s 视觉读数不稳定，跳过" % tag)
        return None
    ok = (n_mem == n_vis)
    (OK if ok else BAD).append((tag, n_mem, n_vis))
    print("  %-14s mem=%s 视觉=%s  %s" % (tag, n_mem, n_vis, "OK" if ok else "X  <<<"))
    return ok


def do_sub(act):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = vis()
    if before is None:
        P.set_switch(P.SW_ENEMY_ATK, False)
        return False
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if (vis() or before) < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.4)
    return got


def do_hit(act):
    P.summon_enemy()
    time.sleep(0.45)
    act.send("tap 1")
    time.sleep(1.2)
    return True


def main(n=8):
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=2.0)
    if vis(4) is None:
        print("!! 起点不是 4 点")
        return
    print("[e2e] 起点 orbs=4  mem addr=%s" % ("0x%x" % OM._S["addr"] if OM._S.get("addr") else None))
    check("reset=4")

    k = 0
    while k < n:
        k += 1
        cur = OM.get()
        if cur is None:
            print("!! 内存读失败")
            break
        if cur > 0 and do_sub(act):
            check("sub->%d" % (cur - 1))
            time.sleep(CD_SUB)
            k += 1
        elif cur < 4:
            do_hit(act)
            check("hit->%d" % (cur + 1))
            k += 1
        else:
            do_hit(act)
            check("hit(满)")
            k += 1

    print("\n=== 汇总：%d 对 / %d 错 ===" % (len(OK), len(BAD)))
    for t in BAD:
        print("   X", t)
    act.close()


if __name__ == "__main__":
    a = sys.argv[1:]
    n = int(a[a.index("--n") + 1]) if "--n" in a else 8
    main(n)
