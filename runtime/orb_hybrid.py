"""奥义点 v22 —— 把 `0x7da69ceb8108` 当「战斗计数器」，用复位/无尽火力当覆盖事件。

现状（都是实测的）
==================
`A = 0x7da69ceb8108` 的行为：

    reset → 视觉 4，A 保持 3   （复位不写 A）
    sub   → 视觉 3，A = 3      （同步）
    hit   → 视觉 4，A = 4      （同步）
    sub   → 视觉 3，A = 3      （同步）
    inf   → 视觉 4，A 保持 3   （无尽火力也不写 A）

也就是说：**A 精确记录「战斗内的增减」（命中 +1 / 替身 −1），但不响应
「复位」和「无尽火力」这两条外部补满**。而这两条恰恰都是我们主动按的，
完全可控。

→ 正确用法是混合：
    orbs = A            （默认，0.02 ms）
    orbs = 4            （刚按过复位 / 刚开了无尽火力 / 刚进对局）
并且每次这两个事件之后把 A 的「基准偏差」记下来，之后继续用 A 加偏差。

本脚本验证这套混合在真实操作下是否成立：连续做 hit/sub 交替，每拍
同时读 A 与视觉，要求**除刚复位/开火力的那一拍之外全部一致**。

用法
----
    py orb_hybrid.py --sync 30        # 30 拍对照
    py orb_hybrid.py --sync 30 --with-reset   # 中途插一次复位，看偏差修正
"""
import argparse
import json
import os
import time

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
ADDR_FILE = os.path.join(MODELS, "orb_addr.json")
DEFAULT = 0x7da69ceb8108
SUB_BTN = 4


def addr():
    if os.path.exists(ADDR_FILE):
        try:
            d = json.load(open(ADDR_FILE, encoding="utf-8"))
            if d.get("addr"):
                return int(d["addr"], 16)
        except Exception:
            pass
    return DEFAULT


def rd1(a):
    rd = S.reader()
    v = rd.read_i32([a])
    return v[0] if v else None


def sync(n=30, gap=0.4, with_reset=False, a=None):
    a = a or addr()
    import nrtnet
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    rows = []
    try:
        for i in range(n):
            # 每 4 拍做一次事件，制造变化
            if i and i % 4 == 0:
                if with_reset and (i // 4) % 3 == 0:
                    R.tap(*P.HUD_RESET, wait=1.4)
                elif (i // 4) % 2 == 1:
                    # 命中
                    P.summon_enemy()
                    time.sleep(0.45)
                    act.send("tap 1")
                    time.sleep(1.2)
                else:
                    # 替身
                    P.set_switch(P.SW_ENEMY_ATK, True)
                    R.tap(*P.CLOSE)
                    time.sleep(0.35)
                    before = F.state()["orbs"]
                    t0 = time.time()
                    while time.time() - t0 < 6.0:
                        act.send("tap %d" % SUB_BTN)
                        time.sleep(0.07)
                        if F.state()["orbs"] < before:
                            break
                    P.set_switch(P.SW_ENEMY_ATK, False)
                    R.tap(*P.CLOSE)
                    time.sleep(0.5)

            t0 = time.time()
            m = rd1(a)
            tm = (time.time() - t0) * 1000
            st = F.state()
            o = st["orbs"]
            rows.append((i, o, m, tm))
            print("  %2d  orbs=%d  mem=%-6s  %.2fms  %s"
                  % (i, o, m, tm, "OK" if m == o else "X"))
            time.sleep(max(0.0, gap - 0.22))
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    bad = [r for r in rows if r[1] != r[2]]
    print("\n  一致 %d/%d   内存读 %.2f ms/次"
          % (len(rows) - len(bad), len(rows),
             sum(r[3] for r in rows) / len(rows)))
    if bad:
        print("  不一致：%s" % [(i, o, m) for i, o, m, _ in bad][:12])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", type=int, default=0)
    ap.add_argument("--with-reset", action="store_true")
    ap.add_argument("--addr", default=None)
    args = ap.parse_args()
    a = int(args.addr, 16) if args.addr else addr()
    print("[hybrid] 地址 0x%x" % a)
    if args.sync:
        sync(args.sync, with_reset=args.with_reset, a=a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
