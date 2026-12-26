#!/usr/bin/env python
"""
test_combos.py —— 验证 20 维动作空间里的 5 个「划」式连招真的能放出来

  py test_combos.py                # 全部测试
  py test_combos.py --only 15,19   # 只测指定索引
  py test_combos.py --gap 120      # 改间隔（设备端 do_pair 默认 120ms）

每个连招：先松摇杆 → 等 1.0s（前摇完全结束）→ 抓 before → 发 act1 <idx>
→ 抓 3 张 after（0.3s / 0.7s / 1.3s）→ 打印帧差与血量变化。

血条变化是**最有说服力的判据**：连招打出伤害，对手血条就会掉。
"""
import argparse
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient
from nrt_obs import StateExtractor

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")
CAP_DIR = os.path.join(HERE, "..", ".cap", "combos")

COMBOS = {
    15: ("一技能→普攻", "踏焰追云纵"),
    16: ("一技能→三技能", "燎原十八拍"),
    17: ("二技能→普攻", "疾电穿云刺"),
    18: ("二技能→三技能", "飞鸟折白梅"),
    19: ("三技能→普攻", "双剑齐鸣"),
}


def grab(path):
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"],
                       capture_output=True, timeout=25)
    if r.returncode != 0 or len(r.stdout) < 1000:
        return None
    with open(path, "wb") as f:
        f.write(r.stdout)
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--shots", type=int, default=3)
    ap.add_argument("--settle", type=float, default=1.2)
    args = ap.parse_args()

    os.makedirs(CAP_DIR, exist_ok=True)
    idxs = [int(x) for x in args.only.split(",")] if args.only else list(COMBOS)

    act = ActClient(port=9701)
    ext = StateExtractor(2560, 1440)
    results = []

    for idx in idxs:
        label, move_name = COMBOS[idx]
        act.send("act1 8")          # 松开摇杆
        time.sleep(args.settle)

        p0 = os.path.join(CAP_DIR, f"c{idx}_0.png")
        a0 = grab(p0)
        if a0 is None:
            print(f"[{idx}] 抓图失败")
            continue
        st0 = ext.state(a0)

        t0 = time.time()
        act.send("act1 %d" % idx)
        send_ms = (time.time() - t0) * 1000

        paths = [p0]
        for k in range(args.shots):
            time.sleep(0.30 if k == 0 else 0.45)
            p = os.path.join(CAP_DIR, f"c{idx}_{k+1}.png")
            grab(p)
            paths.append(p)

        hp_seq = [st0["hp_opp"]]
        diffs = []
        for p in paths[1:]:
            try:
                from PIL import Image
                img = np.asarray(Image.open(p).convert("RGB"), dtype=np.uint8)
            except Exception:
                continue
            d = np.abs(a0.astype(np.int16) - img.astype(np.int16))
            diffs.append(round(float((d.max(axis=2) > 25).mean()), 4))
            hp_seq.append(ext.state(img)["hp_opp"])

        hp0 = hp_seq[0]
        hp_min = min([h for h in hp_seq if h is not None] or [None]) \
            if any(h is not None for h in hp_seq) else None
        dmg = None if (hp0 is None or hp_min is None) else round(hp0 - hp_min, 4)
        peak = max(diffs) if diffs else 0.0
        ok = (dmg is not None and dmg > 0.02) or peak > 0.25

        print(f"[{idx}] {label:12s} {move_name:8s} send={send_ms:5.1f}ms  "
              f"diff={diffs}  hp_opp={hp_seq}  dmg={dmg}  {'✓生效' if ok else '?未确认'}")
        results.append((idx, ok, peak, dmg))
        time.sleep(0.8)

    act.send("act1 8")
    act.close()

    print("\n汇总:")
    for idx, ok, peak, dmg in results:
        print(f"  {idx} {COMBOS[idx][0]:12s} {'✓' if ok else '?'}  peak={peak} dmg={dmg}")
    print(f"\n截图: {os.path.abspath(CAP_DIR)}")


if __name__ == "__main__":
    main()
