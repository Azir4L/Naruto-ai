"""找「替身」HUD 按钮：受击瞬间才会亮起

用户规则：替身只能受击时释放，消耗 1 奥义点。
做法：开「敌人攻击」→ 连拍 → 找「只有受击后若干帧才出现的按钮」→ 点击验证奥义点 4→3。

    py find_substitute.py
"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import orbs_hud as O
import panel as P
import relaunch as R

# 只在 HUD 按钮区找（右下 + 左下）
ROI = (840, 1440, 1500, 2560)   # y0,y1,x0,x1


def hp(rec):
    v = S.read_words([rec["self_cur"], rec["self_max"]], timeout=20)
    return S.sgn(v[0]) / (S.sgn(v[1]) or 1) if len(v) == 2 else None


def main():
    rec = S.load()
    if not rec or rec["pid"] != S.pid():
        rec = S.locate()
    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, True, verbose=False)
    R.tap(*P.HUD_RESET)
    time.sleep(1.2)

    y0, y1, x0, x1 = ROI
    print("静息基线 …")
    base = O.grab()
    for _ in range(3):
        im = O.grab()
        base = np.minimum(base, im)  # 取三帧最小值 = 最暗（按钮未亮）
    print("等受击 …")
    prev = hp(rec)
    t0 = time.time()
    hit_frame = None
    while time.time() - t0 < 30:
        im = O.grab()
        cur = hp(rec)
        if cur is not None and prev is not None and cur < prev - 0.003:
            hit_frame = im
            print("  受击 %.1fs  self %.4f -> %.4f" % (time.time() - t0, prev, cur))
            break
        prev = cur
    if hit_frame is None:
        print("30 秒内没被打到，退出")
        return

    a = base[y0:y1, x0:x1].astype(int)
    b = hit_frame[y0:y1, x0:x1].astype(int)
    diff = (b.sum(axis=2).astype(int) - a.sum(axis=2).astype(int))
    m = diff > 120
    print("受击新增亮区像素 %d" % m.sum())
    if m.sum() == 0:
        return
    col = m.sum(axis=0)
    runs = []
    inr = False
    for i, v in enumerate(col):
        if v > 25 and not inr:
            s = i
            inr = True
        elif v <= 25 and inr:
            if i - s > 25:
                runs.append((s + x0, i + x0))
            inr = False
    if inr:
        runs.append((s + x0, len(col) + x0))
    print("候选段：", runs)
    for s, e in runs:
        sub = m[:, s - x0:e - x0]
        rows = np.nonzero(sub.sum(axis=1) > 10)[0]
        if len(rows) == 0:
            continue
        cy = (rows[0] + rows[-1]) // 2 + y0
        print("  按钮 ≈ (%d, %d)  宽 %d 高 %d"
              % ((s + e) // 2, cy, e - s, rows[-1] - rows[0]))

    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)


if __name__ == "__main__":
    main()
