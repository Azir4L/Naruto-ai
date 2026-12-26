"""air_probe —— 验证「对方离地高度 / 浮空倒地等级」两维在战斗中真的会变。

背景（用户 m39538）：
    「我觉得敌人的倒地状态也可以加入观测维度，应该可以用模型高度来描述，
      这样有时可以用扫地的技能或平a或通灵密卷来衔接或拉扯」

为什么要单独探针：`autoplay` 里 obs42 跑通了形状，但首采 585 行
`v[40]/v[41]` 全是 0 —— 当时根因是 `Expert.read()` 没透传 `hopp`（已修）。
修完必须确认「数值本身在战斗中有变化」，否则 obs42 依然是死维。

判据（三态都要出现）：
    0 GROUND  地面        —— 贴身走过去时
    1 UP      浮空        —— 平A/技能把木桩打飞
    2 DOWN    倒地记忆    —— 落地后 8 拍内

跑法（cwd 必须是 runtime/，且先让 dashboard 让位）：
    py -u air_probe.py --secs 40
"""
import os
import sys
import time
import argparse
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=40.0)
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--pattern", default="attack",
                    help="attack=平A连打 / skill=技能轮流 / idle=只观察")
    a = ap.parse_args()

    import obs_ext as OX
    import pos_live as PL
    import nrt_hold as NH
    import nrtnet

    act = None
    if a.pattern != "idle":
        try:
            act = nrtnet.ActClient()
        except Exception as e:
            print("  [warn] ActClient 建连失败，退化成只观察: %s" % e)
            act = None

    tk = OX.AirTracker()
    rows = []
    t0 = time.time()
    period = 1.0 / max(1.0, a.hz)
    n = 0
    last_fire = 0.0
    skill_cycle = ["skill1", "skill2", "skill3", "c3a", "c1a"]

    print("=== air_probe ===")
    print("pattern=%s secs=%.0f hz=%.0f" % (a.pattern, a.secs, a.hz))

    while time.time() - t0 < a.secs:
        now = time.time()
        # ---- 读高度 ----
        try:
            pr = PL.read()
        except Exception as e:
            print("  [warn] pos_live.read 失败: %s" % e)
            pr = None
        h = None if pr is None else pr.get("hopp")
        hself = None if pr is None else pr.get("hself")
        lv, hn = tk.step(h)
        rows.append((now - t0, h, lv, hself))

        # ---- 打 ----
        if act is not None and now - last_fire >= 0.35:
            last_fire = now
            try:
                if a.pattern == "attack":
                    NH.press(act, 9)
                else:
                    nm = skill_cycle[n % len(skill_cycle)]
                    idx = {"skill1": 10, "skill2": 11, "skill3": 12,
                           "c3a": 21, "c1a": 17}[nm]
                    NH.press(act, idx)
                n += 1
            except Exception as e:
                print("  [warn] press 失败: %s" % e)

        sl = period - (time.time() - now)
        if sl > 0:
            time.sleep(sl)

    # ---- 汇总 ----
    good = [r for r in rows if r[1] is not None]
    print("\n采样 %d 次，有效高度 %d 次，下发 %d 次" % (len(rows), len(good), n))
    if not good:
        print("!! 一次高度都没读到 —— 检查 pos_live 的 opp 是否有效")
        return 2

    hs = [r[1] for r in good]
    hs_sorted = sorted(hs)
    print("hopp  min %.4f  p50 %.4f  p90 %.4f  max %.4f  uniq %d"
          % (hs_sorted[0], hs_sorted[len(hs_sorted) // 2],
             hs_sorted[int(len(hs_sorted) * 0.9)], hs_sorted[-1],
             len(set(round(x, 3) for x in hs))))

    cnt = collections.Counter(r[2] for r in rows)
    print("air_lv 分布: " + "  ".join(
        "%s=%d" % (OX.AIR_NAME.get(k, k), v) for k, v in sorted(cnt.items())))
    print("达标: " + ("是（0/1/2 三态都出现）" if all(k in cnt for k in (0.0, 1.0, 2.0))
                    else "否 —— 缺 " + str([k for k in (0.0, 1.0, 2.0) if k not in cnt])))

    # 打印最戏剧性的 30 拍（高度变化最大的窗口）
    print("\n--- 高度变化最大的窗口 ---")
    best_i, best_d = 0, -1.0
    for i in range(1, len(rows)):
        if rows[i][1] is None or rows[i - 1][1] is None:
            continue
        d = abs(rows[i][1] - rows[i - 1][1])
        if d > best_d:
            best_d, best_i = d, i
    lo = max(0, best_i - 12)
    hi = min(len(rows), best_i + 12)
    for r in rows[lo:hi]:
        print("  t=%6.2f  hopp=%s  lv=%s  hself=%s"
              % (r[0], ("None" if r[1] is None else "%+.4f" % r[1]),
                 OX.AIR_NAME.get(r[2], r[2]),
                 ("None" if r[3] is None else "%+.4f" % r[3])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
