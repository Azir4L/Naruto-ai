# -*- coding: utf-8 -*-
"""奥义点常驻：2 Hz 抓一条横带（y 120..205），像素判据读双方奥义点，写 models/live_orb.json。

为什么独立进程而不是塞进 hb_live：
  · hb_live 跑 12 Hz，只走内存，一拍 30~60 ms。
  · 像素读一次要 0.23 s（fastshot.grab_rows 一条 band），塞进去会把 hb 拖到 4 Hz。
  · 奥义点变化频率是人手级（一秒最多两次），2 Hz 足够。

判据见 runtime/orb_px.py 顶部注释：**蓝通道均值 > 150 = 点亮**，
我方紫三角 / 敌方菱形共用同一个阈值（亮度判据做不到，已实测否掉）。

用法：py -u runtime/orb_live.py [--hz 2] [--once] [--print]
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "live_orb.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=2.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--print", dest="pr", action="store_true")
    a = ap.parse_args()

    import orb_px

    n = 0
    t0 = time.time()
    while True:
        t_start = time.time()
        r = orb_px.read()
        r["t"] = round(time.time(), 3)
        r["hz"] = round(n / max(1e-6, time.time() - t0), 1) if n else None
        try:
            tmp = OUT + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False)
            for _k in range(20):
                try:
                    os.replace(tmp, OUT)
                    break
                except PermissionError:
                    time.sleep(0.002)
        except Exception as e:
            print("[orb] 写盘失败 %s" % e, flush=True)
        n += 1
        if a.pr or a.once:
            print("[orb] ok=%s S=%s O=%s B=%s/%s"
                  % (r.get("ok"), r.get("self"), r.get("opp"),
                     r.get("self_b"), r.get("opp_b")), flush=True)
        if a.once:
            return 0
        dt = 1.0 / max(0.5, a.hz) - (time.time() - t_start)
        if dt > 0:
            time.sleep(dt)


if __name__ == "__main__":
    sys.exit(main())
