#!/usr/bin/env python
"""
orb_pair.py —— 用「敌方奥义点归零」做**静态**差分，定位奥义点字段

原理（关键：完全不依赖时序，不会因为连点/掉血而引入噪声）
----------------------------------------------------------
训练场左侧面板的「奥义」按钮消耗的是**敌方**奥义点（实测 4 → 0），
而我们自己不受影响。所以：

    状态 A：我方 4，敌方 4   → 读 self 表 + opp 表
    面板「奥义」
    状态 B：我方 4，敌方 0   → 同一批地址重读

判据：**opp 表里 4→0 变了、self 表同偏移没变** 的位置。
这是「对称结构 + 单侧变化」，比任何连点差分都干净。

用法
----
    py orb_pair.py                 # 窗 ±0x2000
    py orb_pair.py --win 8192
    py orb_pair.py --watch 0x...   # 只盯某个偏移看全程
"""
import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

ADB_SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
OPP_PIP_Y0, OPP_PIP_Y1 = 136, 166
OPP_PIP_X = (2110, 2147, 2184, 2221)
OPP_ON = 105


def enemy_orbs_fast():
    """读右上角 4 颗橙金菱形（敌方奥义点）。"""
    band = F.grab_rows(OPP_PIP_Y0, OPP_PIP_Y1)
    if band is None:
        return -1
    row_off = OPP_PIP_Y0
    n = 0
    for x in OPP_PIP_X:
        y = 150 - row_off
        patch = band[max(0, y - 6):y + 7, x - 9:x + 10, :3].astype(np.float32)
        if patch.size == 0:
            continue
        lum = patch.mean()
        if lum > OPP_ON:
            n += 1
    return n


def read_table(rd, base, size):
    b, bad = rd.read_block(base, size)
    if len(b) < size:
        b = b + bytes(size - len(b))
    return np.frombuffer(b, dtype=np.int32).copy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--win", type=int, default=0x2000)
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--watch", default="")
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("!! 读不到状态")
        return 1
    sb = int(st["self"]["addr"], 16) - 0x18
    ob = int(st["opp"]["addr"], 16) - 0x18
    rd = S.reader()
    win = args.win
    print("self base 0x%x   opp base 0x%x   窗口 ±0x%x" % (sb, ob, win), flush=True)

    # ---- 确保双方都满点 ----
    R.tap(*P.HUD_RESET, wait=1.2)
    for _ in range(4):
        R.tap(*P.OPEN, wait=0.8)
        R.tap(*P.BTN_ULT, wait=0.8)
        R.tap(*P.CLOSE, wait=0.7)
    time.sleep(0.8)

    print("  先让敌方奥义点归零，确认可读 …", flush=True)
    eo = enemy_orbs_fast()
    print("    enemy orbs = %d" % eo, flush=True)
    if eo < 0:
        print("!! 读不到敌方菱形")
        return 1

    # 复位再来一遍，这次用于采样
    R.tap(*P.HUD_RESET, wait=1.2)
    A_self = read_table(rd, sb - win, win * 2)
    A_opp = read_table(rd, ob - win, win * 2)
    ea = enemy_orbs_fast()
    print("[A] 敌方 orbs=%d" % ea, flush=True)

    R.tap(*P.OPEN, wait=0.9)
    R.tap(*P.BTN_ULT, wait=0.9)
    R.tap(*P.CLOSE, wait=0.8)
    time.sleep(0.9)

    B_self = read_table(rd, sb - win, win * 2)
    B_opp = read_table(rd, ob - win, win * 2)
    eo2 = enemy_orbs_fast()
    print("[B] 敌方 orbs=%d" % eo2, flush=True)
    if eo2 >= ea:
        print("!! 敌方奥义点没降（A=%d B=%d），可能面板点空" % (ea, eo2))
        return 1

    n = min(len(A_self), len(B_self), len(A_opp), len(B_opp))
    d_opp = (A_opp[:n] != B_opp[:n])
    d_self = (A_self[:n] != B_self[:n])
    both = d_opp & ~d_self
    idx = np.nonzero(both)[0]
    print("\nopp 变了 %d 处 / self 变了 %d 处 / 只有 opp 变 %d 处" % (
        int(d_opp.sum()), int(d_self.sum()), len(idx)), flush=True)

    rows = []
    for i in idx:
        rows.append((int(i) * 4 - win, int(A_opp[i]), int(B_opp[i])))
    # 优先「小值」变化（0..16）
    small = [r for r in rows if abs(r[1]) <= 16 and abs(r[2]) <= 16]
    print("其中两侧都是小整数（|v|<=16）的：%d 个" % len(small), flush=True)

    def show(label, lst, base, tag):
        print("\n=== %s ===" % label)
        for off, a, b in lst[:args.top]:
            print("   %s 0x%x (%+d)  %d -> %d" % (tag, base + off, off, a, b))
        if len(lst) > args.top:
            print("   … 还有 %d 个" % (len(lst) - args.top))

    show("opp 小整数变化（候选奥义点）", small, ob, "opp")
    if not small:
        show("opp 全部变化（前若干）", rows, ob, "opp")

    # 保存
    out = os.path.join(HERE, "..", ".cap", "orb_pair.txt")
    with open(out, "w", encoding="utf-8") as f:
        for off, a, b in rows:
            f.write("%+d\t%d\t%d\n" % (off, a, b))
    print("\n已写出 %s（%d 行）" % (out, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
