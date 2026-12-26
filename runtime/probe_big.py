"""大范围差分：找奥义点（0..4）/ 替身次数 / 秘卷次数

思路：奥义点满 4 → 放奥义 → 清空。这个 4→0 的跳变在整张表里极少见。
范围默认 0x2000（记录步长 0x160，共 14 个记录），排除单调递增的时间戳类字段。

    py probe_big.py 奥义
    py probe_big.py 替身
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import relaunch as R

PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
BUTTONS = {
    "普攻": (234, 395), "技能一": (444, 395), "技能二": (656, 395), "奥义": (882, 395),
    "通灵": (234, 496), "秘卷": (444, 496), "替身": (656, 496), "召唤": (1096, 496),
}
ENEMY_ATK = (444, 294)
INF_FIRE = (656, 294)
RANGE = 0x2000
TS_OFFS = {0x1D8, 0x2A8, 0x338, 0x408, 0x498, 0x568, 0x6C8}


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def blue(im, x, y):
    c = im[y - 14:y + 14, x - 52:x + 52].astype(int)
    return float(((c[:, :, 0] > 170) & (c[:, :, 1] > 110) & (c[:, :, 2] < 150)).mean())


def ensure_switch(pos, want):
    """幂等地把某个开关设成 want"""
    R.tap(*PANEL_OPEN)
    time.sleep(0.85)
    im = R.grab()
    cur = blue(im, *pos) > 0.05
    if cur != want:
        R.tap(*pos)
        time.sleep(0.8)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.6)
    return cur != want


def snap(base, rng=RANGE):
    n = rng // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "奥义"
    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    print("self 0x%x  范围 0x%X  按钮=%s" % (sb, RANGE, name))

    ensure_switch(INF_FIRE, False)
    ensure_switch(ENEMY_ATK, False)

    print("快照 A …")
    t0 = time.time()
    a = snap(sb)
    print("  %.1fs" % (time.time() - t0))
    time.sleep(1.2)
    print("快照 A' （静置对照）…")
    t0 = time.time()
    a2 = snap(sb)
    print("  %.1fs" % (time.time() - t0))
    ts = {i for i in range(len(a)) if a[i] != a2[i]}

    print("放 %s …" % name)
    R.tap(*PANEL_OPEN)
    time.sleep(0.85)
    R.tap(*BUTTONS[name])
    time.sleep(0.9)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.7)

    print("快照 B …")
    t0 = time.time()
    b = snap(sb)
    print("  %.1fs" % (time.time() - t0))

    print("\n=== 静置也在变的字段（排除）：%d 个 ===" % len(ts))
    for i in sorted(ts):
        print("  +0x%04X" % (i * 4))

    print("\n=== 按下后的新增变化 ===")
    new = []
    for i in range(len(a)):
        if i in ts or a[i] == b[i]:
            continue
        new.append((i * 4, a[i], b[i]))
    if not new:
        print("  无")
    for off, x, y in new:
        print("  +0x%04X  i32 %12d -> %12d (Δ%+d)   f32 %g -> %g"
              % (off, i32(x), i32(y), i32(y) - i32(x), f32(x), f32(y)))

    print("\n血条 self=%.4f opp=%.4f" % (S._bars()["self"], S._bars()["opp"]))


if __name__ == "__main__":
    main()
