#!/usr/bin/env python
"""
probe_combo.py —— 探测技能联动（派生技）

火影手游的技能不是孤立按钮：技能后接普攻、或技能后接另一个技能，
会放出**不同的派生技**。这次的探测就是要把这些组合逐个试出来，
记录画面/伤害差异，最终把「动作」从 15 个单键扩展成「单键 + 组合」。

  py probe_combo.py --list                 # 列出待测组合
  py probe_combo.py --combo 10,9           # 技能1 → 普攻
  py probe_combo.py --combo 10,11          # 技能1 → 技能2
  py probe_combo.py --gap 120 --shots 3

每组组合会：
  1. 抓 before 截图
  2. 依次下发动作（间隔 gap 毫秒）
  3. 抓 3 张 after 截图（0.25s / 0.6s / 1.2s）
  4. 打印伤害数字 OCR 的粗略结果 + 画面差异图
"""
import argparse
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient, CapClient

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")

ACTION_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "still",
                "attack", "skill1", "skill2", "skill3", "substitute", "extra"]

CAP_DIR = os.path.join(HERE, "..", ".cap")


def grab_png(path):
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"],
                       capture_output=True, timeout=20)
    if r.returncode != 0 or len(r.stdout) < 1000:
        return False
    with open(path, "wb") as f:
        f.write(r.stdout)
    return True


def load_rgb(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def diff_stats(a, b):
    d = np.abs(a.astype(np.int16) - b.astype(np.int16))
    return dict(mean=round(float(d.mean()), 3), max=int(d.max()),
                changed=round(float((d.max(axis=2) > 25).mean()), 4))


def run_combo(act, idxs, gap_ms):
    """在一条长连接上连续下发，避免每帧起进程带来的抖动"""
    t0 = time.time()
    for i, a in enumerate(idxs):
        act.send("act1 %d" % a)
        if i < len(idxs) - 1:
            time.sleep(gap_ms / 1000.0)
    return (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--combo", default="", help="逗号分隔的动作索引，如 10,9")
    ap.add_argument("--gap", type=int, default=120, help="两个动作间隔毫秒")
    ap.add_argument("--shots", type=int, default=3)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    COMBOS = [
        ("skill1→attack", [10, 9]),
        ("skill1→skill2", [10, 11]),
        ("skill1→skill3", [10, 12]),
        ("skill2→attack", [11, 9]),
        ("skill2→skill1", [11, 10]),
        ("skill2→skill3", [11, 12]),
        ("skill3→attack", [12, 9]),
        ("skill3→skill2", [12, 11]),
        ("attack×3", [9, 9, 9]),
        ("attack×2→skill1", [9, 9, 10]),
        ("sub→skill1", [13, 10]),
        ("skill1→attack×2", [10, 9, 9]),
    ]

    if args.list:
        for name, seq in COMBOS:
            print(f"  {name:22s} {seq}")
        return

    os.makedirs(CAP_DIR, exist_ok=True)
    act = ActClient(port=9701)

    if args.combo:
        idxs = [int(x) for x in args.combo.split(",")]
        tag = args.tag or "_".join(ACTION_NAMES[i] for i in idxs)
        todo = [(tag, idxs)]
    else:
        todo = COMBOS

    for name, idxs in todo:
        act.send("act1 8")      # 先松开摇杆
        time.sleep(0.4)
        base = os.path.join(CAP_DIR, f"cb_{name}_0.png")
        if not grab_png(base):
            print(f"{name}: 抓图失败")
            continue
        ms = run_combo(act, idxs, args.gap)
        paths = [base]
        for k in range(args.shots):
            time.sleep(0.25 if k == 0 else 0.35)
            p = os.path.join(CAP_DIR, f"cb_{name}_{k+1}.png")
            grab_png(p)
            paths.append(p)

        a0 = load_rgb(paths[0])
        stats = []
        for p in paths[1:]:
            try:
                stats.append(diff_stats(a0, load_rgb(p)))
            except Exception:
                stats.append(None)
        peak = max([s["changed"] for s in stats if s] or [0])
        print(f"{name:22s} send={ms:6.1f}ms  changed={[s['changed'] if s else None for s in stats]}  peak={peak}")
        time.sleep(1.2)

    act.send("act1 8")
    act.close()
    print(f"\n截图在 {os.path.abspath(CAP_DIR)}")


if __name__ == "__main__":
    main()
