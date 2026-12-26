"""air_truth —— 用「血量掉」当真值，反查「被打中时对手离地高度到底是多少」。

为什么必须做这一步：
    `air_stats` 实测 idle（什么都不按）时 `hopp` 就在 0.0707 ~ 0.4914 之间周期
    波动 —— 因为当前木桩是**迪达拉[秽土转生]，骑黏土鸟悬浮的忍者**，待机高度
    本来就不是 0。所以原先拍的 `AIR_MIN = 0.22` 会把 39.9% 的待机帧判成「浮空」。

    而 `hopp` 在攻击期能到 3.0，但同一段里 `self x` 出现 -10.544（场地只有
    ±7.743）说明**有脏读混进来**。所以「3.0 是击飞还是脏读」必须用真值裁决。

真值来源：`htable.read_pair()` 的 opp 血量。只统计「血量下降」的帧，
以及它前后 0.4 s 的高度轨迹 —— 这才是「被打中 → 是否被打飞到空中」。

输出：
    踩地命中（击中但没浮空）的高度分布  vs  浮空命中（击中且升高）的高度分布
    → 据此定 AIR_MIN_ABS（绝对下限）与 AIR_RISE（相对基线抬升）

跑法（cwd=runtime/，先让面板让位）：
    py -u air_truth.py --secs 60 --pattern skill
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SPAN_X = 7.743


def q(v, p):
    if not v:
        return float("nan")
    s = sorted(v)
    return s[min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=60.0)
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--pattern", default="skill")
    a = ap.parse_args()

    import pos_live as PL
    import htable
    import nrt_hold as NH
    import nrtnet

    rd = None
    try:
        import nrtread
        rd = nrtread.open_reader()
    except Exception:
        pass
    PL.refresh_pid()

    act = None
    try:
        act = nrtnet.ActClient()
    except Exception as e:
        print("[warn] ActClient: %s" % e)

    cycle = [("skill1", 10), ("skill3", 12), ("c3a", 21), ("c1a", 17),
             ("skill2", 11), ("attack", 9)]
    boot = [0, 1, 2, 0, 4, 5, 0, 7, 0, 0]

    # 采样序列：每拍 (t, hopp, hp_opp, self_ok, opp_ok)
    seq = []
    t0 = time.time()
    last_fire = 0.0
    last_move = 0.0
    n = 0
    period = 1.0 / max(1.0, a.hz)

    print("=== air_truth  pattern=%s hz=%.0f secs=%.0f ===" % (a.pattern, a.hz, a.secs))
    while time.time() - t0 < a.secs:
        now = time.time()
        try:
            pr = PL.read()
        except Exception:
            pr = None
        try:
            hp = htable.read_pair()
            hp_o = None if hp is None else hp[1]
        except Exception:
            hp_o = None
        s = None if pr is None else pr.get("self")
        o = None if pr is None else pr.get("opp")
        self_ok = bool(s) and abs(s[0]) <= SPAN_X + 0.05 and abs(s[1] - s[2]) < 0.35
        opp_ok = bool(o) and abs(o[0]) <= SPAN_X + 0.05
        seq.append((now - t0, (None if pr is None else pr.get("hopp")), hp_o,
                    self_ok, opp_ok))

        # ---- 驱动 ----
        if act is not None:
            if now - last_fire >= 0.55:
                last_fire = now
                if a.pattern == "skill":
                    nm, idx = cycle[n % len(cycle)]
                else:
                    nm, idx = ("attack", 9)
                try:
                    NH.press(act, idx)
                except Exception:
                    pass
                n += 1
            elif now - last_move >= 0.30:
                last_move = now
                try:
                    act.send("act1 %d" % boot[n % len(boot)])
                except Exception:
                    pass
        sl = period - (time.time() - now)
        if sl > 0:
            time.sleep(sl)

    # ---------------- 分析 ----------------
    print("\n采样 %d 拍，下发 %d 次" % (len(seq), n))
    hs_all = [r[1] for r in seq if r[1] is not None]
    print("全样本 hopp: p10 %.3f p50 %.3f p90 %.3f max %.3f"
          % (q(hs_all, .1), q(hs_all, .5), q(hs_all, .9), q(hs_all, 1.0)))
    print("脏读率: self出盒 %.1f%%  opp出盒 %.1f%%"
          % (100.0 * sum(1 for r in seq if not r[3]) / len(seq),
             100.0 * sum(1 for r in seq if not r[4]) / len(seq)))

    # 找血量下降帧
    hits = []
    for i in range(1, len(seq)):
        p0, p1 = seq[i - 1][2], seq[i][2]
        if p0 is None or p1 is None:
            continue
        if p1 < p0 - 0.0015:      # HIT_EPS
            hits.append(i)
    print("血量下降帧 %d 个" % len(hits))
    if not hits:
        print("!! 没打中过，无法定阈值 —— 换 pattern 或加长")
        return 2

    # 每个命中帧取「命中后 0.5 s 内最大高度」与「命中前基线」
    peak, base, valid_pts = [], [], 0
    for i in hits:
        if not (seq[i][3] and seq[i][4]):
            continue
        valid_pts += 1
        t_hit = seq[i][0]
        pre = [r[1] for r in seq[max(0, i - 8):i] if r[1] is not None]
        post = [r[1] for r in seq[i:min(len(seq), i + 10)] if r[1] is not None]
        if not pre or not post:
            continue
        base.append(min(pre))
        peak.append(max(post))
    print("可用于定阈值的命中 %d 个" % len(base))
    if not base:
        return 3

    rise = [p - b for p, b in zip(peak, base)]
    airborne = [r for r in rise if r >= 0.30]
    grounded = [r for r in rise if r < 0.30]
    print("\n命中后抬升(peak-base):  p10 %.3f  p50 %.3f  p90 %.3f  max %.3f"
          % (q(rise, .1), q(rise, .5), q(rise, .9), q(rise, 1.0)))
    print("  抬升 >= 0.30 的占比 %.1f%%（%d/%d）"
          % (100.0 * len(airborne) / len(rise), len(airborne), len(rise)))
    print("  踩地命中 peak: p50 %.3f p90 %.3f max %.3f"
          % (q([p for p, r in zip(peak, rise) if r < 0.30], .5),
             q([p for p, r in zip(peak, rise) if r < 0.30], .9),
             q([p for p, r in zip(peak, rise) if r < 0.30], 1.0)))
    print("  浮空命中 peak: p50 %.3f p90 %.3f max %.3f"
          % (q([p for p, r in zip(peak, rise) if r >= 0.30], .5),
             q([p for p, r in zip(peak, rise) if r >= 0.30], .9),
             q([p for p, r in zip(peak, rise) if r >= 0.30], 1.0)))
    print("  命中前基线: p50 %.3f p90 %.3f max %.3f"
          % (q(base, .5), q(base, .9), q(base, 1.0)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
