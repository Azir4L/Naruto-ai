"""平 A 连招「稳定性」实测 —— 用户 m39498 的核心指标：不掉招。

═══════════════════════════════════════════════════════════════════════
用户原话（m39498）
═══════════════════════════════════════════════════════════════════════
「对于战斗策略，我觉得更重要的是目前 ai 的连招稳定性吧，即只用平 a
（适量穿插技能）保证命中敌人后能够不掉招（不落地起身）。大部分忍者一直用
整套的平 a（侠佐，并且 a 满伤害最高）或者用其中前几 a（暴怒带土，只用前两 a，
后摇小，不容易掉）就可以保证不掉招了。对于怎么只使用前两 a，可以在 2a 后
使用移动取消后摇，然后再次循环。」

═══════════════════════════════════════════════════════════════════════
为什么这件事比「DPS 表」更根本
═══════════════════════════════════════════════════════════════════════
现有实现（`autoplay.ATTACK_COMBO = 16 / ATTACK_GAP = 0.20`）是**连按 16 次**，
它有两个问题：
  ① 固定 16 次 = 把「整套连招」写死，而不同忍者的最优段数不同
     （侠佐整套 / 暴怒带土只前 2 段）；
  ② 不知道「第 N 段之后该用移动取消后摇再循环」这回事。

═══════════════════════════════════════════════════════════════════════
怎么量「掉招」（训练场木桩不反击，只能从伤害时间曲线看）
═══════════════════════════════════════════════════════════════════════
以 ~20 Hz 采样 `hp_opp`，得到「每次掉血的时刻」序列：
  · `ticks`     掉血次数（多段连招每段各算一次）
  · `max_gap`   **相邻两次掉血的最大间隔**（秒）← 掉招的直接信号：
                全连不掉招时每段间隔很小；一旦对方落地起身，
                下一次命中要等我重新起手，间隔会突然变大
  · `span`      从第一段到最后一段的总时长
  · `total`     总伤害
判据：同一时长窗口内 `total` 高 **且** `max_gap` 小 = 稳定连招。

用法：
    py attack_chain_test.py                       # 默认跑 6 种手法
    py attack_chain_test.py --reps 3 --win 6.0
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))

import htable as HT      # noqa: E402
import nrtnet            # noqa: E402
import nrt_stick         # noqa: E402
import panel as P        # noqa: E402
import relaunch as R     # noqa: E402

ATTACK = 9
T_RESET = (1024, 88)
STILL = 8


def hp_opp(rd=None):
    pr = HT.read_pair() if rd is None else HT.read_pair(rd)
    return None if pr is None else pr[1]


def fresh(act, hold=0.35):
    """复位（敌人回满血 + 回出生点）→ 召唤贴身 → 停稳。"""
    R.tap(*T_RESET, wait=2.0)
    P.summon_enemy()
    time.sleep(0.5)
    act.send("act1 %d" % STILL)
    time.sleep(hold)


# ── 采样器：后台以固定频率读 hp，记录「掉血时刻」 ──────────────────────
class Rec:
    def __init__(self, act, hz=20.0):
        self.act = act
        self.hz = hz
        self.t0 = None
        self.last = None
        self.ticks = []       # [(t, dmg)]
        self.total = 0.0
        self.err = 0

    def start(self):
        self.t0 = time.time()
        self.last = hp_opp()
        self.ticks = []
        self.total = 0.0

    def poll(self):
        h = hp_opp()
        if h is None:
            self.err += 1
            return
        if self.last is not None and h < self.last - 1e-5:
            dt = h - self.last
            self.total += -dt
            self.ticks.append((time.time() - self.t0, -dt))
            self.last = h
        elif h > self.last:
            # 回血（复位/禁止回复没开）→ 重置基线，不污染
            self.last = h


def summarize(rec):
    if not rec.ticks:
        return dict(n=0, total=0.0, max_gap=None, span=0.0, mean_gap=None)
    ts = [t for t, _ in rec.ticks]
    gaps = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
    return dict(
        n=len(rec.ticks),
        total=round(rec.total, 4),
        max_gap=round(max(gaps), 3) if gaps else None,
        mean_gap=round(sum(gaps) / len(gaps), 3) if gaps else None,
        span=round(ts[-1] - ts[0], 3),
    )


# ── 六种手法 ────────────────────────────────────────────────────────────
def pat_n_held(act, n, d=2, gap=0.20, release=True):
    """★ 用户 m39542 的做法：**摇杆一直推着**，中间点平 A。

    「这个移动应该要非常短的时间，否则对面保护值高的时候这个移动可能会导致
      掉招。其实只要一直拉着摇杆就能取消这个平a软后摇了。」

    为什么这样可行：平 A 期间角色被攻击动画锁定，摇杆输入只记方向意图、
    不产生实际位移；只有最后一 A 的**软后摇**那几帧，摇杆才真的把角色推动。
    所以「一直拉着」≈「零时长的移动取消」，不会因为走太远而掉招。

    实现上不需要新协议：`nrtact` 的 `do_move(dir)` 是 finger_down(0) **保持按住**
    （`act1 <dir>` 分支只 `do_btn_up()` 抬 slot 1，不碰 slot 0 的摇杆），
    所以先 `act1 <dir>` 推住、再连点 `act1 9`，摇杆就一直拉着。
    """
    act.send("act1 %d" % d)          # 推住摇杆（不松）
    for i in range(n):
        act.send("act1 %d" % ATTACK)
        if i != n - 1:
            time.sleep(gap)
    if release:
        act.send("act1 %d" % STILL)


def pat_n(act, n, gap=0.20, tail_mv=None, mv=0.14, d=2):
    """连按 n 次（当前实现就是 n=16, gap=0.20）。

    tail_mv: 最后一段打完后是否用移动取消后摇（用户 m39529：
             「大多数最后一 a 都有软后摇（可以用移动，通灵，密卷，技能取消）」）。
             软后摇的意思是「不是硬直，按方向键能立刻打断」——所以只要
             最后一 A 之后立刻推一下摇杆就行，不需要等。
    """
    for i in range(n):
        act.send("act1 %d" % ATTACK)
        if i != n - 1:
            time.sleep(gap)
    if tail_mv is not None:
        act.send("act1 %d" % tail_mv)     # 立刻推摇杆取消软后摇
        time.sleep(mv)
    act.send("act1 %d" % STILL)


def pat_na_move(act, n, gap=0.20, mv=0.14, d=2):
    """打 n 段 → 移动取消后摇 → 循环（用户点名的「2a 后移动取消后摇」）。

    d=2 是 E（+x）方向；`mv` 是移动时长，取 0.14 s —— 太短取消不掉后摇，
    太长会把角色走出射程。这个值要实测调。
    """
    for i in range(n):
        act.send("act1 %d" % ATTACK)
        if i != n - 1:
            time.sleep(gap)
    act.send("act1 %d" % d)          # 移动取消
    time.sleep(mv)
    act.send("act1 %d" % STILL)


def pat_na_move_loop(act, n, reps, gap=0.20, mv=0.14, hold=0.10, d=2):
    """n 段 + 移动取消，循环 reps 轮。"""
    for _ in range(reps):
        pat_na_move(act, n, gap=gap, mv=mv, d=d)
        time.sleep(hold)


def pat_na_skill(act, n, skill=12, gap=0.20, after=0.45):
    """n 段平 A 后接一个技能（「适量穿插技能」）→ 再回平 A。"""
    pat_n(act, n, gap=gap)
    time.sleep(0.10)
    act.send("act1 %d" % skill)
    time.sleep(after)
    act.send("act1 %d" % STILL)


PATTERNS = {
    "A 连按16(gap.20)":        lambda a: pat_n(a, 16),
    "A2 连按16+末尾移动取消":    lambda a: pat_n(a, 16, tail_mv=2),
    "G 拉摇杆+连按16":          lambda a: pat_n_held(a, 16),
    "H 拉摇杆+前2A×4轮":        lambda a: [pat_n_held(a, 2) for _ in range(4)],
    "B 连按8(gap.20)":         lambda a: pat_n(a, 8),
    "B2 连按8+末尾移动取消":     lambda a: pat_n(a, 8, tail_mv=2),
    "C 前2A+移动取消":          lambda a: pat_na_move(a, 2),
    "D 前2A+移动取消×4轮":       lambda a: pat_na_move_loop(a, 2, 4),
    "E 前4A+移动取消×3轮":       lambda a: pat_na_move_loop(a, 4, 3),
    "F 8A+技能(skill3)":        lambda a: pat_na_skill(a, 8, skill=12),
}


def run_one(act, rec, fn, win=4.0, hz=20.0):
    fresh(act)
    rec.start()
    fn(act)
    t_end = time.time() + win
    while time.time() < t_end:
        rec.poll()
        time.sleep(1.0 / hz)
    return summarize(rec)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--win", type=float, default=4.0, help="每种手法后的观察窗（秒）")
    ap.add_argument("--only", default="", help="只跑名字里含这个子串的（调试用）")
    a = ap.parse_args()

    # 关无尽火力（平A本来无 CD）、关敌人攻击（别把我击退）、开禁止回复
    try:
        P.set_switch(P.SW_INF_FIRE, False)
        P.set_switch(P.SW_ENEMY_ATK, False)
        P.set_switch(P.SW_NO_REGEN, True)
    except Exception as e:
        print("[warn] 开关设置失败: %s" % e)

    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)
    rec = Rec(act)

    names = [k for k in PATTERNS if (not a.only or a.only in k)]
    results = {}
    for name in names:
        rows = []
        for i in range(a.reps):
            try:
                rows.append(run_one(act, rec, PATTERNS[name], win=a.win))
            except Exception as e:
                print("  [%s] rep%d 失败: %s" % (name, i + 1, e))
            print("  %-24s rep%d  %s" % (name, i + 1, rows[-1] if rows else "无数据"))
        if rows:
            good = [r for r in rows if r["n"] > 0]
            if good:
                gaps = [r["max_gap"] for r in good if r["max_gap"] is not None]
                mgaps = [r["mean_gap"] for r in good if r["mean_gap"] is not None]
                results[name] = dict(
                    total=round(sum(r["total"] for r in good) / len(good), 4),
                    n=round(sum(r["n"] for r in good) / len(good), 1),
                    # 只有 1 段掉血时没有「间隔」可言（max_gap=None），不能进 max()
                    max_gap=round(max(gaps), 3) if gaps else None,
                    mean_gap=round(sum(mgaps) / len(mgaps), 3) if mgaps else None,
                    span=round(sum(r["span"] for r in good) / len(good), 3),
                )

    print("\n=== 汇总（按总伤害排序；max_gap 越小越稳）===")
    print("  %-26s %8s %6s %9s %9s %7s" % ("手法", "总伤害", "段数", "最大空档", "平均间隔", "跨度"))
    for name, r in sorted(results.items(), key=lambda kv: -kv[1]["total"]):
        print("  %-26s %8.4f %6.1f %9s %9s %7.3f"
              % (name, r["total"], r["n"], r["max_gap"], r["mean_gap"], r["span"]))

    if results:
        best = max(results.items(), key=lambda kv: kv[1]["total"])
        stable = sorted(results.items(), key=lambda kv: (kv[1]["max_gap"] or 99.0))[:2]
        print("\n[结论] 伤害最高：%s（%.4f）" % (best[0], best[1]["total"]))
        print("[结论] 最稳（max_gap 最小）：%s"
              % " / ".join("%s(%ss)" % (k, v["max_gap"]) for k, v in stable))
        # 用户 m39498 的判据：先要稳，再要伤害
        ok = [(k, v) for k, v in results.items()
              if v["max_gap"] is not None and v["max_gap"] <= 0.35]
        if ok:
            ok.sort(key=lambda kv: -kv[1]["total"])
            print("[结论] 满足「不掉招」(max_gap<=0.35s) 里伤害最高：%s（%.4f）"
                  % (ok[0][0], ok[0][1]["total"]))
        else:
            print("[结论] 没有一种手法做到 max_gap<=0.35s —— 需要调 mv/gap 参数")


if __name__ == "__main__":
    main()
