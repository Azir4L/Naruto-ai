"""dump_pairs —— 在对手血表附近的大窗口里找所有 (cur, max) 相邻对

对手血组已知：0x78937a6b5018/5020、50d8/50e0、50e8/50f0（3 份副本，stride 0xC0）。
自机那一组大概率在同一张表里更靠后的位置。这里把 0x78937a6b4000..0x78937a6b7000
全部读回来，按「v[i] <= v[i+1] 且两者都在 [1e5, 4e6]」找出所有可疑对。
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S  # noqa: E402

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
START = 0x78937a6b4000
END = 0x78937a6b7000
STEP = 256


def read_range(start, end):
    words = {}
    addrs = list(range(start, end, 8))
    for i in range(0, len(addrs), STEP):
        part = addrs[i:i + STEP]
        vals = S.read_words(part)
        for a, v in zip(part, vals):
            words[a] = v - (1 << 32) if v > (1 << 31) else v
    return words


def main():
    print("pid=%s" % S.pid())
    words = read_range(START, END)
    print("读到 %d 个 8 字节槽（%.0f%% 非零）"
          % (len(words), 100.0 * sum(1 for v in words.values() if v) / max(1, len(words))))

    keys = sorted(words)
    print("\n== 形似 (cur, max) 的相邻对 ==")
    for a in keys:
        b = a + 8
        if b not in words:
            continue
        x, y = words[a], words[b]
        if 100000 <= x <= 4000000 and 100000 <= y <= 4000000 and x <= y:
            print("  0x%x  cur=%-9d max=%-9d ratio=%.4f" % (a, x, y, x / y))

    print("\n== 所有 3.0e6~3.3e6 附近的槽（满血常数族） ==")
    for a in keys:
        v = words[a]
        if 2900000 <= v <= 3300000:
            print("  0x%x  %d" % (a, v))


if __name__ == "__main__":
    main()
