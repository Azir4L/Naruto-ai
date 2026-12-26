"""air_check —— attack 期间打印完整坐标，判断 hopp 大值是「真击飞」还是「地址读偏」。

背景：`air_probe --pattern attack` 跑 45s 得到 hopp p50=1.54 / max=3.18，
远超正常击飞 0.49，而且 hself 也漂到 0.6（我方站立应恒 0）→ 怀疑地址被复用。
本脚本把 self/opp 三个分量全打出来，一眼能看出是「y 涨 z 不涨」（真浮空）
还是「y/z 同时乱跳」（地址错）。
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=20.0)
    ap.add_argument("--pattern", default="attack")
    a = ap.parse_args()

    import pos_live as PL
    import nrt_hold as NH
    import nrtnet

    act = None
    if a.pattern != "idle":
        try:
            act = nrtnet.ActClient()
        except Exception as e:
            print("[warn] ActClient: %s" % e)

    t0 = time.time()
    last = 0.0
    print("=== air_check  pattern=%s ===" % a.pattern)
    print("%7s %-34s %-34s %6s %6s %6s" %
          ("t", "self(x,y,z)", "opp(x,y,z)", "hself", "hopp", "dist"))
    while time.time() - t0 < a.secs:
        now = time.time()
        try:
            st = PL.read()
        except Exception as e:
            print("  read fail %s" % e)
            time.sleep(0.2)
            continue
        s, o = st["self"], st["opp"]
        print("%7.2f (%+7.3f,%+7.3f,%+7.3f)   %-28s %6s %6s %6s" %
              (now - t0, s[0], s[1], s[2],
               ("None" if o is None else
                "(%+7.3f,%+7.3f,%+7.3f)" % (o[0], o[1], o[2])),
               "%.3f" % st["hself"],
               ("None" if st["hopp"] is None else "%.3f" % st["hopp"]),
               ("None" if st["dist"] is None else "%.2f" % st["dist"])))
        if act is not None and now - last >= 0.5:
            last = now
            idx = 9 if a.pattern == "attack" else 12
            try:
                NH.press(act, idx)
            except Exception as e:
                print("  press fail %s" % e)
        time.sleep(0.25)
    return 0


if __name__ == "__main__":
    sys.exit(main())
