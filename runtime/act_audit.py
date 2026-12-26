# -*- coding: utf-8 -*-
"""动作执行确认矩阵：把 16 个攻击动作各发一次，用 `action_mirror` 看游戏是否真执行。

这是「审计采集链路」（goal ①）的直接证据 ——
过去我们只能靠「伤害归因」间接判断动作有没有生效，
现在游戏自己的 `PlayerModel +0x5a0` 会写下 actionID。

输出三列：
    idx  名称        期望 actionID      实测 actionID（去重）      判定

判定规则：
    OK      实测集合 ⊆ 期望集合，且非空
    PARTIAL 只命中一部分
    MISS    实测没有出现任何期望值（= 这一招根本没被游戏接收）
    SKIP    木桩血量为 0（已死），无法判断
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import action_mem as AM          # noqa: E402
import action_mirror as MX       # noqa: E402
import nrt_hold as H             # noqa: E402
import nrt_actions as A          # noqa: E402

# 每招发完后采样多久（秒）。招式的 actionID 写入很快，2.5 s 足够覆盖
# 前摇 + 判定；`summon` 的尾伤跨 3.4 s 但 actionID 只在起手写一次。
SETTLE = 2.5
GAP = 1.2          # 招式之间的间隔，避免上一招的硬直吃掉下一招

CASES = [
    (9, "attack"), (10, "skill1"), (11, "skill2"), (12, "skill3"),
    (14, "extra"), (15, "summon"), (16, "scroll"),
    (17, "c1a"), (18, "c1c2"), (19, "c2a"), (20, "c3c2"), (21, "c3a"),
    (22, "ult_a"), (23, "ult_b"), (24, "ult_c"), (25, "c1La"), (26, "c3La"),
]


def collect(rd, actor, secs, hz=50.0):
    """在 secs 内高频采样 action_mirror，返回出现过的 actionID 集合（含顺序）。"""
    seen = []
    t0 = time.time()
    step = 1.0 / hz
    prev = None
    while time.time() - t0 < secs:
        r = MX.read(rd=rd, actor=actor)
        if r:
            cur = r["cur"]
            if cur != prev:
                seen.append(cur)
                prev = cur
        time.sleep(step)
    return seen


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="逗号分隔的动作名，如 skill1,attack")
    ap.add_argument("--settle", type=float, default=SETTLE)
    a = ap.parse_args()

    only = set(x.strip() for x in a.only.split(",") if x.strip())

    AM.reset()
    rd = AM.reader()
    acts = AM.actors(force=True)
    if len(acts) < 2:
        print("演员不足:", acts)
        return 2
    me = acts[1][0]
    print("[me] %#x  model=%#x" % (me, MX.read(rd=rd, actor=me)["model"]))
    print("[cfg] settle=%.1fs gap=%.1fs\n" % (a.settle, GAP))

    import nrtnet
    act = nrtnet.ActClient()
    rows = []
    try:
        for idx, nm in CASES:
            if only and nm not in only:
                continue
            q0 = MX.read(rd=rd, actor=me)
            act.send("act1 8")       # 先抬杆，保证后续按键能被接收
            time.sleep(0.25)
            try:
                H.press(act, idx)
            except Exception as e:
                print("  %-8s press 失败: %s" % (nm, e))
                rows.append((idx, nm, "-", "ERROR"))
                continue
            got = collect(rd, me, a.settle)
            # 去掉基线里的常驻值
            base = {0, q0["prev"] if q0 else 0}
            eff = [g for g in got if g not in (0,)]
            exp = MX.EXPECT.get(idx, set())
            hit = sorted(set(eff) & exp)
            if not eff:
                verdict = "NOCHG"
            elif not exp:
                verdict = "?"
            elif hit == sorted(set(eff)):
                verdict = "OK"
            elif hit:
                verdict = "PARTIAL"
            else:
                verdict = "MISS"
            rows.append((idx, nm, " ".join(str(x) for x in eff), verdict))
            print("  [%2d] %-8s 期望 %-12s 实测 %-18s %s"
                  % (idx, nm, sorted(exp) if exp else "-",
                     eff if eff else "-", verdict))
            time.sleep(GAP)
    finally:
        act.close()

    print("\n=== 汇总 ===")
    from collections import Counter
    c = Counter(r[3] for r in rows)
    print("  ", dict(c))
    ok = [r[1] for r in rows if r[3] == "OK"]
    miss = [r[1] for r in rows if r[3] in ("MISS", "NOCHG")]
    print("  OK  :", ", ".join(ok) if ok else "-")
    print("  未确认:", ", ".join(miss) if miss else "-")
    return 0


if __name__ == "__main__":
    sys.exit(main())
