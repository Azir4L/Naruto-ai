"""找冷却/能量字段：关掉「无尽火力」→ 放技能 → 连续采样 → 找「先变后回」的字段

判定：
- 计时器（时间戳类）：单调递增，永不回落 → 排除
- 冷却（CD）：按下瞬间变为某值，然后单调趋近 0 或回到初值 → 目标
- 能量：按下瞬间下降，之后缓慢回升 → 目标

    py probe_cd.py skill3 20
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import relaunch as R

BTN = {"attack": (2224, 1168), "skill1": (2064, 1264),
       "skill2": (2024, 992), "skill3": (2288, 904)}
PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
INF_FIRE = (656, 294)
RANGE = 0x600
STEP = 0.4


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def blue(im, x, y):
    c = im[y - 14:y + 14, x - 52:x + 52].astype(int)
    return float(((c[:, :, 0] > 170) & (c[:, :, 1] > 110) & (c[:, :, 2] < 150)).mean())


def set_infinite_fire(on):
    R.tap(*PANEL_OPEN)
    time.sleep(0.9)
    im = R.grab()
    cur = blue(im, *INF_FIRE) > 0.05
    if cur != on:
        R.tap(*INF_FIRE)
        time.sleep(0.8)
        im = R.grab()
        cur = blue(im, *INF_FIRE) > 0.05
        print("无尽火力 → %s (%.3f)" % ("开" if cur else "关", blue(im, *INF_FIRE)))
    else:
        print("无尽火力已是 %s" % ("开" if cur else "关"))
    R.tap(*PANEL_CLOSE)
    time.sleep(0.6)


def snap(base):
    n = RANGE // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def main():
    act = sys.argv[1] if len(sys.argv) > 1 else "skill3"
    dur = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0
    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18

    set_infinite_fire(False)

    print("采基线 …")
    for _ in range(3):
        base = snap(sb)
        time.sleep(STEP)
    R.tap(*BTN[act])
    t_press = time.time()
    print("按下 %s，连续采样 %.0fs（间隔 %.1fs）" % (act, dur, STEP))

    seq = [base]
    ts = [0.0]
    while time.time() - t_press < dur:
        seq.append(snap(sb))
        ts.append(time.time() - t_press)
        time.sleep(STEP)

    n = len(seq[0])
    print("\n共 %d 列；非恒定列全列：" % n)
    shown = 0
    for i in range(n):
        col = [s[i] for s in seq]
        if len(set(col)) == 1:
            continue
        inc = all(col[k] <= col[k + 1] for k in range(len(col) - 1))
        dec = all(col[k] >= col[k + 1] for k in range(len(col) - 1))
        tag = "单调↑" if inc and not dec else ("单调↓" if dec and not inc else "★非单调")
        iv = [i32(x) for x in col]
        fv = [f32(x) for x in col]
        spread_i = max(iv) - min(iv)
        spread_f = max(fv) - min(fv) if all(abs(x) < 1e6 for x in fv) else -1
        if spread_f > spread_i and 0 < spread_f < 1e5:
            view, vals = "float", ["%.4f" % x for x in fv]
        else:
            view, vals = "int", [str(x) for x in iv]
        shown += 1
        print("  +0x%03X %-6s %s  %s" % (i * 4, tag, view, " → ".join(vals[:12])))
    print("变化列共 %d 个" % shown)


if __name__ == "__main__":
    main()
