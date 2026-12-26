"""mem_hp28 —— pair 候选直接按「现值/最大值 ≈ 血条比例」筛选，不再二次伤害

mem_hp27 的问题是「敌人攻击」每一轮都掉 0.10~0.22，二次 hurt 极易把自机打死。
这里改成：pair 扫描拿到候选后，一次性把它们全部读回来，直接比对血条，不需要再掉血。
"""
import os
import re
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R  # noqa: E402
import nrt_state as S  # noqa: E402
import mem_hp26 as H  # noqa: E402

ADB = H.ADB
SERIAL = H.SERIAL
CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")


def pull(remote, local):
    os.makedirs(CAP, exist_ok=True)
    dst = os.path.join(CAP, local)
    subprocess_run = __import__("subprocess").run
    subprocess_run([ADB, "-s", SERIAL, "pull", remote, dst],
                   capture_output=True, text=True)
    return dst


def parse_addrs(path):
    d = open(path, "rb").read()
    magic, count, rounds, hz = struct.unpack("<IIII", d[:16])
    addrs = struct.unpack("<%dQ" % count, d[16:16 + 8 * count])
    return list(addrs)


def read_chunk(addrs):
    """读一批地址的 int32 值（值本身按 Lua 整数存在低 4 字节）。"""
    out = []
    step = 220
    for i in range(0, len(addrs), step):
        part = addrs[i:i + step]
        out += S.read_words(part)
    return out


def main():
    print("pid=%d" % H.pid())
    H.enemy_attack(False)
    R.tap(*H.RESET if hasattr(H, "RESET") else (1024, 88))
    time.sleep(1.8)
    print("复位 self=%.4f opp=%.4f" % (H.bar_self(), H.bar_opp()))

    print("[1] 打到 0.40~0.50")
    x = H.hurt_self(0.45, tries=12)
    time.sleep(0.8)
    bar = H.bar_self()
    print("  现在 self=%.4f" % bar)
    lo, hi = max(0.05, bar - 0.04), min(0.98, bar + 0.04)

    print("[2] pair 扫描 [%.3f, %.3f]" % (lo, hi))
    out = H.nrt("--pair", "--stride", "8",
                "--ratio", "%.4f,%.4f" % (lo, hi),
                "--pair-max", "2000000,4000000",
                "--sample", "0.3", "--hz", "2",
                "--out", "/data/local/tmp/sp3.bin")
    print(out[-400:])
    m = re.search(r"\[pair\]\s*(\d+)\s*addresses", out)
    if not m or int(m.group(1)) == 0:
        print("  0 候选")
        return

    print("[3] 拉回候选地址表")
    p = pull("/data/local/tmp/sp3.bin", "sp3.bin")
    addrs = parse_addrs(p)
    print("  %d 个候选" % len(addrs))

    print("[4] 一次读回所有 (cur, max) 并与血条比对")
    inter = []
    for a in addrs:
        inter += [a, a + 8]
    vals = read_chunk(inter)
    print("  读到 %d 个值" % len(vals))
    best = []
    for i in range(0, len(vals) - 1, 2):
        cur_w, max_w = vals[i], vals[i + 1]
        cur = cur_w - (1 << 32) if cur_w > (1 << 31) else cur_w
        mx = max_w - (1 << 32) if max_w > (1 << 31) else max_w
        if mx <= 0 or cur < 0:
            continue
        r = cur / mx
        if abs(r - bar) <= 0.02:
            best.append((abs(r - bar), addrs[i // 2], cur, mx, r))
    best.sort()
    print("  与血条相符的 %d 个：" % len(best))
    for d, a, cur, mx, r in best[:20]:
        print("    0x%x  cur=%d  max=%d  ratio=%.4f  diff=%+.4f" % (a, cur, mx, r, r - bar))


if __name__ == "__main__":
    main()
