"""live 数据准确性诊断：真读一拍，跟内存表/画面三方对一下。

用法：
    cd runtime && py -u ../prog/diag_live.py            # 只读 3 拍
    cd runtime && py -u ../prog/diag_live.py --move 2   # 读 → 走 E → 再读

为什么要它：面板上「血量 / CD / 位置」三块数据来自三条完全不同的链路
（hp_side.json 的 int32、决策层自己算的 last[] 计时、tf_dd 的 Q32 坐标），
任何一条错都会让面板骗人。这个脚本把它们各自的原始值全打出来，不经过面板。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, os.path.abspath(RT))

import htable as HT          # noqa: E402
import nrt_state as S        # noqa: E402
import tf_dd as DD           # noqa: E402


def line(tag, v):
    print("[%s] %s" % (tag, v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--move", type=int, default=-1, help="读完之后往这个方向走 1.6s")
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()

    pid = DD.pid()
    line("pid", pid)
    line("transform", DD.addrs())

    for i in range(a.n):
        pr = HT.read_pair()
        st = S.read(validate=False, with_orbs=True, with_opp_orbs=True)
        pos = DD.read(p=pid)
        line("pair", pr)
        if pr:
            s_cur, s_max, o_cur, o_max = pr[2]
            line("hp raw", "self %d/%d=%.4f   opp %d/%d=%.4f"
                 % (s_cur, s_max, s_cur / s_max, o_cur, o_max, o_cur / o_max))
        line("state", {k: (st.get(k) or {}).get("ratio") for k in ("self", "opp")})
        line("orbs", (st.get("orbs") or {}))
        line("pos", pos)
        time.sleep(0.4)

    if a.move >= 0:
        import nrtnet as NET
        ac = NET.ActClient()
        print("[move] dir %d 1.6s" % a.move)
        ac.send("reset")
        ac.send("move %d" % a.move)
        time.sleep(1.6)
        ac.send("move 8")
        time.sleep(0.5)
        ac.send("reset")
        ac.close()
        pos2 = DD.read(p=pid)
        line("pos after", pos2)
        line("pair after", HT.read_pair())

    return 0


if __name__ == "__main__":
    sys.exit(main())
