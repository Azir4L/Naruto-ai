"""实测「平A连招」到底怎么按才会掉血。

═══════════════════════════════════════════════════════════════════════
背景（用户 2026-11-05：「目前的 ai 还不会用平 a 连招」）
═══════════════════════════════════════════════════════════════════════
查代码发现的第一层原因：`autoplay.PRIORITY` 里**根本没有 "attack"**：
    PRIORITY = ['c3c2','c1a','skill1','c3a','skill2','c1c2','c2a','skill3','scroll']
所以采集器从来不会按普攻键 → 训练数据里 attack 样本数为 0 → BC 当然学不会。

但「加进去」之前必须先搞清楚一件事：**单点普攻到底有没有伤害**。
早前记录（COLLECTION_AUDIT）写的是「普攻单点 0 伤害（即使贴脸）」，
如果属实，那单加一个 index 9 进 PRIORITY 也没用，得改成**连按**。

本脚本就量这个：
  A 组：单点 1 次
  B 组：连按 N 次（N = 2/3/5/8），间隔 gap（0.12/0.20/0.30 s）
  C 组：按住不放（长按 1.0 s / 2.0 s）
每一组都先复位回满血、召唤贴身、记 hp0、执行、等 1.5 s、读 hp1。

判据：`hp1 < hp0 - 0.002` 算命中。
输出每组的总伤害与命中率，直接回答「平A要不要连按、间隔多少」。

用法：
    py attack_combo_test.py
    py attack_combo_test.py --reps 3 --gaps 0.10,0.15,0.25
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))

import htable as HT
import nrtnet
import nrt_stick
import panel as P
import relaunch as R

ATTACK = 9
T_RESET = (1024, 88)
SETTLE = 1.5


def hp_opp():
    pr = HT.read_pair()
    return None if pr is None else pr[1]


def fresh(act):
    """复位（敌人回满血 + 回出生点）→ 召唤贴身 → 停稳。"""
    R.tap(*T_RESET, wait=2.0)
    P.summon_enemy()
    time.sleep(0.6)
    act.send("act1 8")
    time.sleep(0.25)


def tap_n(act, idx, n, gap):
    """连按 n 次，每次之间 gap 秒。"""
    for i in range(n):
        act.send("act1 %d" % idx)
        if i != n - 1:
            time.sleep(gap)
    time.sleep(0.12)
    act.send("act1 8")   # 松手
    time.sleep(SETTLE)


def hold(act, idx, sec):
    """按住不放：下发后不松，等 sec 再松。"""
    act.send("act1 %d" % idx)
    time.sleep(sec)
    act.send("act1 8")
    time.sleep(SETTLE)


def trial(act, kind, n=1, gap=0.15):
    fresh(act)
    h0 = hp_opp()
    if kind == "tap":
        tap_n(act, ATTACK, n, gap)
    else:
        hold(act, ATTACK, n)
    h1 = hp_opp()
    if h0 is None or h1 is None:
        return None, None, None
    return h0, h1, (h1 < h0 - 0.002)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--gaps", default="0.10,0.15,0.25")
    ap.add_argument("--counts", default="2,3,5,8")
    a = ap.parse_args()

    # 无尽火力只管技能 CD，普攻本来没 CD；这里关掉它、关掉敌人攻击，
    # 让木桩站着不动，避免「敌人打过来把我击退」污染位移与命中判定。
    try:
        P.set_switch(P.SW_INF_FIRE, False)
        P.set_switch(P.SW_ENEMY_ATK, False)
        P.set_switch(P.SW_NO_REGEN, True)   # 禁止回复，血只降不升
    except Exception as e:
        print("[warn] 开关设置失败: %s" % e)
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)

    rows = []

    def run(label, kind, n=1, gap=0.15):
        hits, dmgs = 0, []
        for _ in range(a.reps):
            h0, h1, hit = trial(act, kind, n=n, gap=gap)
            if h0 is None:
                continue
            dmgs.append(max(0.0, h0 - h1))
            hits += 1 if hit else 0
        d = (sum(dmgs) / len(dmgs)) if dmgs else 0.0
        rows.append((label, hits, a.reps, d, max(dmgs) if dmgs else 0.0))
        print("  %-24s 命中 %d/%d   平均伤害 %.4f   最大 %.4f"
              % (label, hits, a.reps, d, max(dmgs) if dmgs else 0.0))

    print("=== A 组：单点普攻 ===")
    run("单点 1 次", "tap", n=1)

    print("\n=== B 组：连按 N 次 ===")
    for gap in [float(x) for x in a.gaps.split(",")]:
        for n in [int(x) for x in a.counts.split(",")]:
            run("连按 %d 次 gap=%.2fs" % (n, gap), "tap", n=n, gap=gap)

    print("\n=== C 组：按住不放 ===")
    for sec in (1.0, 2.0):
        run("按住 %.1fs" % sec, "hold", n=sec)

    print("\n=== 汇总（按平均伤害排序）===")
    rows.sort(key=lambda r: -r[3])
    for label, h, tot, d, mx in rows:
        print("  %-24s 伤害 %.4f  (命中 %d/%d)" % (label, d, h, tot))

    best = rows[0] if rows else None
    if best and best[3] > 0.002:
        print("\n[结论] 普攻要按「%s」才有伤害，平均 %.4f" % (best[0], best[3]))
        print("[结论] 单点普攻伤害 %.4f → %s"
              % (next((r[3] for r in rows if r[0] == "单点 1 次"), 0.0),
                 "确实要连按" if best[0] != "单点 1 次" else "单点就够"))
    else:
        print("\n[结论] 所有组合都打不出伤害 —— 普攻可能只在特定条件下生效"
              "（连招派生、需要命中间隔、或该忍者普攻不吃这个按键）")


if __name__ == "__main__":
    main()
