"""回放/实战里能不能读到游戏状态？——三条已知传感器逐个试。

判据不是「读到了数」，而是「数在变」：
  * htable  : 血量表 (cur,max) 在回放里应该随战斗推进单调下降
  * orb     : 奥义点应该 4→3→2 变化
  * pos     : 坐标应该随走位变化

做法：以 N Hz 采 12 拍，报每个字段的唯一值数。
若全为 1 → 回放里没有活对象，回放拿不到 obs（此时 f1 解不解都没用）。

★ 签名（实测）：
    htable.read_pair(rd=None) -> (ratio_s, ratio_o, raw4) 或 None
    orb_mem.get(force=False)  -> int（**不接 reader**；缓存失效会自己触发 locate，回放里要禁用）
    pos_live.read()           -> (self_pos, opp_pos) 或 None
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def screen_state(R, np):
    a = R.grab()
    time.sleep(0.20)
    b = R.grab()
    motion = float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())
    std = float(a[864:1080, 896:1664].std())
    return motion, std


def probe(n=12, hz=3.0):
    import numpy as np
    import relaunch as R
    import nrtread as NR
    import htable as HT
    import pos_live as PM
    import orb_mem as OM
    import field_norm as FN

    NR.reset_reader()
    rd = NR.Reader()
    sid = HT.load_side()
    print("[probe] pid=%s  血量表 pid=%s  self=0x%x opp=0x%x"
          % (rd.pid(), sid.get("pid"), sid.get("self") or 0, sid.get("opp") or 0))
    PM.reload()

    cols = {"hp_s": [], "hp_o": [], "orb_s": [], "sx": [], "sy": [], "sz": [],
            "ox": [], "oy": [], "oz": [], "dist": []}
    motions = []
    orb_bad = False

    for i in range(n):
        t0 = time.time()
        row = {}
        try:
            pr = HT.read_pair(rd)
            if pr:
                row["hp_s"], row["hp_o"] = round(pr[0], 6), round(pr[1], 6)
            else:
                row["hp"] = None
        except Exception as e:
            row["hp_err"] = str(e)[:40]
        if not orb_bad:
            try:
                row["orb_s"] = OM.get()
            except Exception as e:
                row["orb_err"] = str(e)[:40]
                orb_bad = True          # 一次失败就别再试，避免触发 locate
        try:
            st = PM.read()
            if st:
                sp, op = st[0], st[1]
                row["sx"], row["sy"], row["sz"] = [round(v, 4) for v in sp]
                row["ox"], row["oy"], row["oz"] = [round(v, 4) for v in op]
                d = FN.ground_dist(sp, op)
                row["dist"] = round(d, 4) if d is not None else None
        except Exception as e:
            row["pos_err"] = str(e)[:40]

        for k in cols:
            if row.get(k) is not None:
                cols[k].append(row[k])
        if i % 3 == 0:
            m, s = screen_state(R, np)
            motions.append((round(m, 2), round(s, 1)))
        print("  [%02d] %s" % (i, row))
        dt = time.time() - t0
        time.sleep(max(0.0, 1.0 / hz - dt))

    print("\n[probe] 本段每个字段的唯一值数：")
    any_alive = False
    for k, v in cols.items():
        if not v:
            print("  %-6s 无数据" % k)
            continue
        u = len(set(v))
        if u > 1:
            any_alive = True
        print("  %-6s n=%-3d 唯一=%-3d %s" % (k, len(v), u, "← 在变" if u > 1 else "恒定"))
    if motions:
        print("  屏幕 motion/std:", motions)
        playing = any(m > 3 or s > 30 for m, s in motions)
        print("  ▶ 判定在播放/战斗中" if playing else "  ■ 判定静止")
    print("\n[probe] 结论：%s"
          % ("有字段在变 → 回放里能读状态" if any_alive else "全部恒定 → 回放里读不到活状态"))
    return any_alive


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--hz", type=float, default=3.0)
    ap.add_argument("--open", action="store_true", help="先打开精彩战报第一条")
    a = ap.parse_args()

    if a.open:
        import relaunch as R
        import replay_grab as RG
        R.tap(227, 853)
        time.sleep(2.0)
        R.tap(333, 827)
        time.sleep(2.0)
        R.tap(RG.WATCH_X, RG.ROW_Y[0])
        print("[probe] 已点观看，等 12 s 进战斗")
        time.sleep(12.0)

    probe(a.n, a.hz)


if __name__ == "__main__":
    main()
