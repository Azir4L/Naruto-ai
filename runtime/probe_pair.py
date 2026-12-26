#!/usr/bin/env python
"""
probe_pair.py —— 探测「划」式连招的间隔窗口

用户确认：所谓「划」不是拖拽手势，而是**短间隔内的两次独立点击**。
关键参数就是这个间隔 gap —— 太短游戏还在前摇里吃不到，太长就退化成
两个技能各打各的。本脚本按 gap 扫描，逐组抓图比对，找出真正触发
派生技的窗口。

  py probe_pair.py --gap 40,60,80,100,120,160 --shots 3
  py probe_pair.py --only 1,0            # 只测某个组合
  py probe_pair.py --gap 80 --only 2,3 --shots 4

输出：每个 (组合, gap) 的画面变化峰值 + 截图路径，肉眼/后续脚本可判读。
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

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")
CAP_DIR = os.path.join(HERE, "..", ".cap", "pair")

# 按钮索引：0 普攻 / 1 蓝雷遁(二技能) / 2 红环(一技能) / 3 紫漩涡(奥义) / 4 替身
NAMES = {0: "attack", 1: "skill_blue", 2: "skill_red", 3: "ultimate", 4: "sub"}

# (起点, 终点) —— 只测有派生意义的组合
COMBOS = [
    (2, 0),   # 一技能 划 普攻  → 踏焰追云纵
    (2, 3),   # 一技能 划 奥义  → 燎原十八拍（格挡）
    (1, 0),   # 二技能 划 普攻  → 疾电穿云刺
    (1, 3),   # 二技能 划 奥义  → 飞鸟折白梅
    (3, 0),   # 奥义 划 普攻    → 双剑齐鸣（强化）
]


def grab(path):
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"],
                       capture_output=True, timeout=20)
    if r.returncode != 0 or len(r.stdout) < 1000:
        return False
    with open(path, "wb") as f:
        f.write(r.stdout)
    return True


def load(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)


def changed(a, b):
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return round(float((d > 25).mean()), 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", default="60,90,120,160", help="逗号分隔的间隔毫秒")
    ap.add_argument("--shots", type=int, default=3)
    ap.add_argument("--only", default="", help="只测 a,b 组合")
    ap.add_argument("--rest", type=float, default=1.6, help="每组之间歇多久（等技能回好）")
    args = ap.parse_args()

    gaps = [int(x) for x in args.gap.split(",") if x.strip()]
    if args.only:
        a, b = [int(x) for x in args.only.split(",")]
        combos = [(a, b)]
    else:
        combos = COMBOS

    os.makedirs(CAP_DIR, exist_ok=True)
    act = ActClient(port=9701)

    rows = []
    for (a, b) in combos:
        for gap in gaps:
            act.send("act1 8")      # 松开摇杆
            time.sleep(0.3)
            base = os.path.join(CAP_DIR, f"p{a}{b}_g{gap}_0.png")
            if not grab(base):
                continue
            act.send("pair %d %d %d" % (a, b, gap))

            shots = [base]
            for k in range(args.shots):
                time.sleep(0.22 if k == 0 else 0.30)
                p = os.path.join(CAP_DIR, f"p{a}{b}_g{gap}_{k+1}.png")
                grab(p)
                shots.append(p)

            a0 = load(shots[0])
            seq = []
            for p in shots[1:]:
                try:
                    seq.append(changed(a0, load(p)))
                except Exception:
                    seq.append(None)
            peak = max([x for x in seq if x is not None] or [0])
            name = f"{NAMES.get(a,a)}→{NAMES.get(b,b)}"
            rows.append((name, gap, seq, peak))
            print(f"{name:24s} gap={gap:4d} changed={seq}  peak={peak}")
            time.sleep(args.rest)

    act.send("act1 8")
    act.close()

    print("\n=== 汇总（按 peak 排序）===")
    for name, gap, seq, peak in sorted(rows, key=lambda r: -r[3]):
        print(f"  peak={peak:.4f}  gap={gap:4d}  {name}")


if __name__ == "__main__":
    main()
