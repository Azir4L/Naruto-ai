"""差分探针：读整张 fighter table → 做一个动作 → 再读，打印所有变化的字段

用来找查克拉（能量）、技能冷却、替身次数、奥义点这类小整数。

    py probe_delta.py skill1
    py probe_delta.py skill2
    py probe_delta.py skill3
    py probe_delta.py attack
    py probe_delta.py idle
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import relaunch as R

RANGE = 0x800

BTN = {
    "attack": (2224, 1168),
    "skill1": (2064, 1264),
    "skill2": (2024, 992),
    "skill3": (2288, 904),
}


def int32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x))[0]


def snap(base, nbytes=RANGE):
    n = nbytes // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def tables():
    rec = S.load()
    if not rec:
        rec = S.locate()
    return rec["self_cur"] - 0x18, rec["opp_cur"] - 0x18


def show_diff(tag, a, b):
    out = []
    for i in range(len(a)):
        if a[i] != b[i]:
            out.append((i * 4, int32(a[i]), int32(b[i])))
    if not out:
        print("  %s: 无变化" % tag)
        return out
    print("  %s: %d 处变化" % (tag, len(out)))
    for off, x, y in out:
        d = y - x
        extra = ""
        if abs(x) < 1e6 and abs(y) < 1e6:
            extra = "  Δ=%+d" % d
        print("    +0x%03X  %12d -> %12d%s   f32 %.6g -> %.6g"
              % (off, x, y, extra, f32(x & 0xFFFFFFFF), f32(y & 0xFFFFFFFF)))
    return out


def main():
    act = sys.argv[1] if len(sys.argv) > 1 else "idle"
    sb, ob = tables()
    print("self 0x%x  opp 0x%x  动作=%s" % (sb, ob, act))

    a_s, a_o = snap(sb), snap(ob)
    bars = S._bars()
    print("基线血条 self=%.4f opp=%.4f" % (bars["self"], bars["opp"]))
    # 用于区分「时间流逝」与「动作效果」：先静置同样时长做对照
    print("\n[静置对照]")
    time.sleep(1.6)
    b_s, b_o = snap(sb), snap(ob)
    ds = show_diff("SELF", a_s, b_s)
    do = show_diff("OPP", a_o, b_o)

    if act in BTN:
        print("\n[动作 %s]" % act)
        R.tap(*BTN[act])
        time.sleep(1.6)
        c_s, c_o = snap(sb), snap(ob)
        ds2 = show_diff("SELF", b_s, c_s)
        do2 = show_diff("OPP", b_o, c_o)
        print("\n[动作相对静置的新增变化]")
        base_s = {o for o, _, _ in ds}
        base_o = {o for o, _, _ in do}
        for off, x, y in ds2:
            mark = "" if off in base_s else "  ★"
            print("  SELF +0x%03X  %12d -> %12d%s" % (off, x, y, mark))
        for off, x, y in do2:
            mark = "" if off in base_o else "  ★"
            print("  OPP  +0x%03X  %12d -> %12d%s" % (off, x, y, mark))
    print("\n血条 self=%.4f opp=%.4f" % (S._bars()["self"], S._bars()["opp"]))


if __name__ == "__main__":
    main()
