"""指针游走找子对象：奥义点不在 fighter 表本体里，就在它指向的子对象里

做法：
  1. 读 self fighter 表前 0x800 字节，取出所有看着像指针的值（高 32 位非 0 且在 0x7000_0000_0000..0x7fff_ffff_ffff）
  2. 解引用，每个读 0x200 字节
  3. 命中前后各做一遍，diff 出变化的偏移 —— 奥义点会在这里面

    py probe_ptr.py           读一次并列出指针
    py probe_ptr.py --diff    命中前后 diff
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import panel as P
import relaunch as R

PTR_RANGE = 0x800        # fighter 表里找指针的范围
SUB_RANGE = 0x200        # 每个子对象读多少


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def raw(base, rng):
    n = rng // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def ptrs_of(vals):
    """(偏移, 指针值)"""
    out = []
    for i in range(0, len(vals) - 1, 2):
        hi, lo = vals[i + 1], vals[i]
        if hi == 0:
            continue
        p = (hi << 32) | lo
        if 0x700000000000 <= p <= 0x7FFFFFFFFFFF:
            out.append((i * 4, p))
    return out


def main():
    rec = S.load()
    if not rec or rec["pid"] != S.pid():
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    print("self base 0x%x" % sb)

    head = raw(sb, PTR_RANGE)
    ps = ptrs_of(head)
    print("指针 %d 个：" % len(ps))
    for off, p in ps:
        print("  +0x%03X -> 0x%x" % (off, p))

    if "--diff" not in sys.argv:
        return

    # 子对象快照
    def subsnap():
        out = {}
        for off, p in ps:
            out[off] = raw(p, SUB_RANGE)
        return out

    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)
    R.tap(*P.HUD_RESET)
    time.sleep(1.0)
    P.summon_enemy()

    t0 = time.time()
    a = subsnap()
    print("子对象快照 A 完成 %.1fs" % (time.time() - t0))
    time.sleep(0.8)
    a2 = subsnap()
    noise = {}
    for off in ps:
        k = off[0] if isinstance(off, tuple) else off
        noise[k] = {i for i in range(SUB_RANGE // 4)
                    if a[k][i] != a2[k][i]}
    print("静置噪声统计完成")

    R.tap(*P.HUD_SKILL1)
    time.sleep(1.1)
    b = subsnap()

    print("\n=== 命中后新增变化 ===")
    cnt = 0
    for off, p in ps:
        for i in range(SUB_RANGE // 4):
            if i in noise[off]:
                continue
            if a2[off][i] == b[off][i]:
                continue
            cnt += 1
            x, y = i32(a2[off][i]), i32(b[off][i])
            print("  obj+0x%03X(0x%x) +0x%03X  %d -> %d (Δ%+d)  f32 %g -> %g"
                  % (off, p, i * 4, x, y, y - x, f32(a2[off][i]), f32(b[off][i])))
    if not cnt:
        print("  无")


if __name__ == "__main__":
    main()
