"""air_stats —— 量化两个可疑现象，决定 obs42 的高度维要不要加门。

现象 A（idle 自振荡）：什么都不按，`hopp` 在 0.07 ↔ 0.49 之间来回。
    如果这是「角色自己的待机动画」（当前木桩是迪达拉[秽土转生]，飞行忍者），
    那 0.22 的 AIR_MIN 会把待机也判成浮空 → 这一维永远 =1，白加。
现象 B（攻击期脏读）：连续平A时 `self` 出现 x=-10.543（出场地），
    `opp` 出现 y=+3.446（高度 2.97）。
    我方是攻击方、站着不动，hself 却漂到 0.605 → 一定是读到了别人的内存。

本脚本只读不写，两种状态各跑一段，输出分布 + 脏读率。

跑法（cwd=runtime/）：
    py -u air_stats.py --idle 20 --attack 25
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SPAN_X = 7.743


def pct(v, q):
    if not v:
        return float("nan")
    s = sorted(v)
    i = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[i]


def run(secs, pattern, hz):
    import pos_live as PL
    import nrt_hold as NH
    import nrtnet

    act = None
    if pattern != "idle":
        try:
            act = nrtnet.ActClient()
        except Exception as e:
            print("  [warn] ActClient: %s" % e)

    ts, hs, hss = [], [], []
    bad_self = bad_opp = bad_self_h = 0
    period = 1.0 / max(1.0, hz)
    t0 = time.time()
    last = 0.0
    n = 0
    while time.time() - t0 < secs:
        now = time.time()
        st = PL.read()
        s, o = st["self"], st["opp"]
        n += 1
        ts.append(now - t0)
        if st["hopp"] is not None:
            hs.append(st["hopp"])
        hss.append(st["hself"])
        # 脏读判据
        # ★ 2026-11-08 纠正：原来这里还数「self 浮空」当成脏读，是错的。
        #   实测 self x=-7.7484（贴墙不动）、z=-0.8181（不动）、只有 y 从 -0.1055
        #   升到 +0.3205 → hself 0.50→0.81。那是**侠隐佐助平A的上挑弧线**，
        #   我方真的离地了。真正该数的脏读是「x 冲出场外」（冲刺位移帧的假写法），
        #   而这个已经被 pos_live._in_box 拦掉，所以这里改用 clean_stats 计量。
        if abs(s[0]) > SPAN_X + 0.05 or abs(s[1] - s[2]) > 0.35:
            bad_self += 1
        if st["hself"] > 0.20 and pattern != "idle":
            bad_self_h += 1
        # ★ 2026-11-08：opp 出盒**不是脏读**。木桩被连招打退到墙外后
        #   opp x 会稳定停在 -8.60（实测 35/190 帧），这是合法状态，
        #   autoplay 专门有 OPP_OUT_MARGIN/OPP_OUT_LIMIT 处理它。
        #   这里只数「读错地址」量级的离谱值。
        if o is not None and (abs(o[0]) > 12.0 or abs(o[1]) > 8.0 or abs(o[2]) > 8.0):
            bad_opp += 1
        if act is not None and now - last >= 0.42:
            last = now
            try:
                NH.press(act, 9)
            except Exception:
                pass
        sl = period - (time.time() - now)
        if sl > 0:
            time.sleep(sl)

    print("\n--- %s  %d 采样 ---" % (pattern, n))
    print("hopp   min %.4f  p10 %.4f  p50 %.4f  p90 %.4f  max %.4f"
          % (pct(hs, 0), pct(hs, .1), pct(hs, .5), pct(hs, .9), pct(hs, 1)))
    # ★ 2026-11-08：不能再用「hopp >= 常数」当浮空率 —— AIR_MIN=0.22 已被实测推翻
    #   （迪达拉待机就在 0.07~0.49 起伏）。这里改成把整段高度喂给 AirTracker，
    #   报**判级结果**的分布，这才是 obs42 真正会看到的东西。
    import obs_ext as OX
    tk = OX.AirTracker()
    lvs = [tk.step(h)[0] for h in hs]
    cnt = {}
    for lv in lvs:
        cnt[lv] = cnt.get(lv, 0) + 1
    print("air_lv 判级: " + "  ".join(
        "%s=%d(%.0f%%)" % (OX.AIR_NAME.get(k, k), v, 100.0 * v / max(1, len(lvs)))
        for k, v in sorted(cnt.items())))
    print("地面基线学成 baseline = %s  (迪达拉应在 0.07 附近)"
          % ("None" if tk.baseline is None else "%.4f" % tk.baseline))
    print("hself  min %.4f  p50 %.4f  max %.4f"
          % (pct(hss, 0), pct(hss, .5), pct(hss, 1)))
    import pos_live as _PL
    print("清洗 clean_stats = %s  (self=冲刺位移帧被拦, opp 应恒 0)" % (_PL.clean_stats(),))
    print("self 离地帧 hself>0.20: %d (%.1f%%)  ← 上挑弧线是真的，不是脏读"
          % (bad_self_h, 100.0 * bad_self_h / max(1, n)))
    return hs, hss


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--idle", type=float, default=20.0)
    ap.add_argument("--attack", type=float, default=25.0)
    ap.add_argument("--hz", type=float, default=15.0)
    a = ap.parse_args()

    if a.idle > 0:
        run(a.idle, "idle", a.hz)
    if a.attack > 0:
        run(a.attack, "attack", a.hz)
    return 0


if __name__ == "__main__":
    sys.exit(main())
