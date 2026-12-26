"""在大范围里找「值等于某数」的字段 —— 用于定位奥义点（0..4）

当前状态（用户实测规则）：
  - 无限火力**开** → 敌人技能无 CD 且奥义点始终满（4）
  - 无限火力**关** → 敌人奥义点按正常规则积累/消耗
  - 复位 → 敌方奥义点满
  - 命中对手 +1（上限 4）；放奥义清空；替身消耗 1 且只能受击时释放

    py find_val.py 4 0x8000       找值==4 的 8 字节对齐 int64
    py find_val.py 4 0x8000 f     找 float 视图 ==4
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def main():
    target = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    rng = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x8000
    mode = sys.argv[3] if len(sys.argv) > 3 else "i"

    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    ob = rec["opp_cur"] - 0x18
    print("范围 0x%X  target=%d  mode=%s" % (rng, target, mode))

    n = rng // 4
    addrs = []
    for b in (sb, ob):
        addrs += [b + i * 4 for i in range(n)]
    v = S.read_words(addrs)
    v += [0] * (len(addrs) - len(v))
    sv, ov = v[:n], v[n:]

    def report(tag, vals):
        hits = []
        if mode == "f":
            for i in range(n):
                if abs(f32(vals[i]) - target) < 1e-6:
                    hits.append(i * 4)
        else:
            for i in range(0, n - 1, 2):
                if vals[i + 1] != 0:
                    continue
                if i32(vals[i]) == target:
                    hits.append(i * 4)
        print("  %s: %d 处  %s" % (tag, len(hits),
                                   " ".join("+0x%X" % h for h in hits[:40])))
        return set(hits)

    hs = report("SELF", sv)
    ho = report("OPP ", ov)
    print("\n两侧都命中：%s" % (" ".join("+0x%X" % h for h in sorted(hs & ho)) or "无"))
    print("仅 SELF：%s" % (" ".join("+0x%X" % h for h in sorted(hs - ho)) or "无"))
    print("仅 OPP ：%s" % (" ".join("+0x%X" % h for h in sorted(ho - hs)) or "无"))


if __name__ == "__main__":
    main()
