# -*- coding: utf-8 -*-
"""policy_sim —— 用历史 teach 日志离线复放 `pick_skill()`，验证「分档 DPS」改动。

## 为什么需要它

`autoplay.pick_skill()` 是**纯状态函数**（同一观测 → 同一动作），采集日志里的
`aname` 就是它的输出。所以改动排序键之后，可以拿历史日志离线重算：

    for 每一行日志:
        用该行的 dist / orbs 跑 pick_skill()
        记录「新策略会选什么」
    对比「日志里实际选了什麼」

这能在**不占设备**的前提下回答三个问题：

1. 新策略在每招上的样本配额变成多少（`skill1` 有没有从 6 次抬起来）；
2. 新策略的确定性有没有变好（同一 (dist, orbs) 是否总给同一招）；
3. 有没有哪一招被彻底饿死（原本有样本、新策略 0 次）。

## 已知局限（必须写在结论里）

`pick_skill()` 会按 `cd_of()` 过滤「距上次同一动作多久」，所以复放**必须
按时间顺序推进 `last`**，否则所有招都「就绪」，argmax 永远返回同一个
（实测：不推 CD 时 skill3 独占 6067/12115、c3a/scroll/c1a 全饿死 —— 那是
复放器自己的 bug，不是策略的问题）。

本脚本按日志的 `t`（第几拍，10 Hz）推进：每次选完就写
`ex.last[nm] = t * 0.1`，与 `act_once()` 的行为一致。采集期开着无尽火力，
所以用 `COOLDOWN_INF`（`INF_FIRE=True`），这一点也与日志条件一致。

用法：
    py policy_sim.py                       # 扫全部 teach 日志
    py policy_sim.py --glob "../.cap/teach-1106-*.jsonl"
    py policy_sim.py --no-band              # 对照组：用旧的手写全局 DPS
"""
import argparse
import collections
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import autoplay as AP          # noqa: E402
import dps_table as DT         # noqa: E402
import nrt_actions as A        # noqa: E402

ATK = ["attack", "skill1", "skill2", "skill3",
       "c1a", "c1c2", "c2a", "c3c2", "c3a", "scroll"]
HZ = 10.0


def sim(paths, use_band=True, inf_fire=True):
    """按时间顺序复放 pick_skill()，维护 last/资源，统计样本配额。

    `inf_fire=True`（默认）对应采集期实际条件：面板「无尽火力」开着，
    `cd_of()` 走 `COOLDOWN_INF`（0.7~1.2 s 的动画退避）。设 False 则按游戏
    真实 CD（12 s 量级）复放 —— 那样 94% 的机会都因 CD 未就绪而放弃，
    新旧策略的差异会被 CD 闸门完全掩盖（实测只有 760/12158 次能出手）。
    """
    ex = AP.Expert(inject=False, explore=1.0)
    ex.R = AP.load_ranges()
    ex.last = collections.defaultdict(lambda: -1e9)

    want_cnt = collections.Counter()      # 新策略会选什么
    was_cnt = collections.Counter()       # 日志里实际选了什么
    agree = 0
    total_atk = 0
    blocked = 0                            # 因 CD/资源放弃的次数
    determinism = collections.defaultdict(set)   # (band, orbs) -> 新策略给出的招集合
    nrows = 0
    nfiles = 0

    _orig_dt = AP.DT
    _orig_inf = AP.INF_FIRE
    if not use_band:
        AP.DT = None
    AP.INF_FIRE = bool(inf_fire)
    try:
        for f in paths:
            nfiles += 1
            try:
                fh = open(f, encoding="utf-8")
            except OSError:
                continue
            # 每个文件（= 一局或几局）重新开始，last 清空
            ex.last = collections.defaultdict(lambda: -1e9)
            orbs = 4
            with fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    nrows += 1
                    nm_was = r.get("aname") or ""
                    d = (r.get("loc") or {}).get("dist")
                    if d is None:
                        continue
                    # 资源跟踪：日志里有 orbs 就跟着走（奥义点会随技能消耗）
                    ro = r.get("orbs")
                    if ro is not None:
                        orbs = int(ro)
                    now = float(r.get("t") or 0) / HZ
                    st = {"dist": float(d), "orbs": orbs,
                          "hp_s": float(r.get("hp_s") or 1.0),
                          "hp_o": float(r.get("hp_o") or 1.0)}
                    nm_new = ex.pick_skill(st, now)
                    if nm_was in ATK:
                        total_atk += 1
                        was_cnt[nm_was] += 1
                    # ★ 关键：按真实行为记账，否则 argmax 永远同一招
                    if nm_new:
                        ex.last[nm_new] = now
                        want_cnt[nm_new] += 1      # 「这一拍会不会出手」也计入
                        if nm_new in ("skill3", "c3c2", "c3a"):
                            orbs = max(0, orbs - 1)
                        key = (round(float(d), 1), orbs)
                        determinism[key].add(nm_new)
                    else:
                        blocked += 1
    finally:
        AP.DT = _orig_dt
        AP.INF_FIRE = _orig_inf

    return dict(nrows=nrows, nfiles=nfiles, total=total_atk,
                want=dict(want_cnt), was=dict(was_cnt), agree=agree,
                blocked=blocked,
                ndet=len(determinism),
                det_multi=sum(1 for s in determinism.values() if len(s) > 1))


def show(res, title):
    print("=== %s ===" % title)
    print("文件 %d / 行 %d / 旧实际攻击 %d / 新策略出手 %d / 因CD或资源放弃 %d"
          % (res["nfiles"], res["nrows"], res["total"],
             sum(res["want"].values()), res.get("blocked", 0)))
    tw = sum(res["was"].values()) or 1
    tn = sum(res["want"].values()) or 1
    print("%-8s %8s %7s %8s %7s" % ("skill", "旧次数", "旧占比", "新次数", "新占比"))
    for nm in ATK:
        w = res["was"].get(nm, 0)
        n = res["want"].get(nm, 0)
        print("%-8s %8d %6.1f%% %8d %6.1f%%"
              % (nm, w, 100.0 * w / tw, n, 100.0 * n / tn))
    print("确定性桶 %d 个，其中给出多个不同招的 %d 个（越少越好）" % (
        res["ndet"], res["det_multi"]))
    zero = [nm for nm in ATK if res["want"].get(nm, 0) == 0]
    print("被彻底饿死: %s" % (zero or "无"))
    print()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=os.path.join(ROOT, ".cap", "teach-*.jsonl"))
    ap.add_argument("--no-band", action="store_true",
                    help="对照组：关掉分档表，用旧的手写全局 DPS")
    ap.add_argument("--real-cd", action="store_true",
                    help="按游戏真实 CD 复放（默认按采集期的无尽火力 COOLDOWN_INF）")
    a = ap.parse_args()
    paths = sorted(glob.glob(a.glob))
    if not paths:
        print("!! 没有匹配文件: %s" % a.glob)
        return 2
    if DT is not None:
        tbl = DT.reload()
        print("[sim] dps_table cells = %d" % (len(tbl["cells"]) if tbl else 0))

    inf = not a.real_cd
    old = sim(paths, use_band=False, inf_fire=inf)
    new = sim(paths, use_band=True, inf_fire=inf)
    show(old, "旧：手写全局 DPS")
    show(new, "新：距离分档实测表")
    print("=== 变化率（新/旧 次数）===")
    for nm in ATK:
        o = old["want"].get(nm, 0)
        n = new["want"].get(nm, 0)
        if o == 0 and n == 0:
            continue
        print("%-8s %6d -> %6d (%s)" % (
            nm, o, n, "NEW" if o == 0 else "%+.0f%%" % (100.0 * (n - o) / o)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
