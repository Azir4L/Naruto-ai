# -*- coding: utf-8 -*-
"""按 135 位/帧展开 stream，看每一位的时间序列是否像输入开关。

判据：
  * 输入位（按下/松开）应该长时间稳定在 0 或 1，只偶尔翻转
    → 「相邻帧变化率」低（< 0.15）
  * 如果位排列错（帧长不对），每一位都应该是随机噪声
    → 「相邻帧变化率」≈ 0.5（因为该位与别的帧的同位无关）

输出：前 135 位各自的变化率，按变化率升序排；并打印变化率最低的 24 位的开关序列。
"""
import io
import os
import struct
import sys

sys.path.insert(0, os.path.abspath("."))


def rv(b, i):
    s = 0
    r = 0
    while i < len(b):
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if not (c & 0x80):
            break
    return r, i


def parse(b):
    out = []
    i = 0
    while i < len(b):
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if w == 0:
            v, i = rv(b, i)
            out.append((f, 0, v))
        elif w == 2:
            L, i = rv(b, i)
            if i + L > len(b):
                out.append((f, 2, b[i:]))
                break
            out.append((f, 2, b[i:i + L]))
            i += L
        elif w == 5:
            out.append((f, 5, b[i:i + 4]))
            i += 4
        elif w == 1:
            out.append((f, 1, b[i:i + 8]))
            i += 8
        else:
            break
    return out


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    W = int(sys.argv[2]) if len(sys.argv) > 2 else 135
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw) if f == 3][0]
    sub = parse(blk)[0][2]
    it = parse(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    ts = [struct.unpack("<f", v)[0] for f, w, v in it if f == 6 and w == 5]
    frames = len(ts)

    # 展开成 frames × W 的位矩阵
    bits = []
    for f in range(frames):
        row = []
        for k in range(W):
            idx = f * W + k
            byte = stream[idx >> 3]
            row.append((byte >> (idx & 7)) & 1)
        bits.append(row)

    # 每一位的翻转率
    stats = []
    for k in range(W):
        col = [bits[f][k] for f in range(frames)]
        flips = sum(1 for a, b in zip(col, col[1:]) if a != b)
        rate = flips / max(1, frames - 1)
        on = sum(col) / frames
        stats.append((rate, k, on))

    print("帧 %d × 每帧 %d 位；随机噪声的翻转率应 ≈ 0.50" % (frames, W))
    print("\n=== 翻转率最低的 24 位（像输入开关的候选）===")
    print("  bit   翻转率   按下比例")
    for rate, k, on in sorted(stats)[:24]:
        print("  %3d   %.3f    %.3f" % (k, rate, on))

    print("\n=== 翻转率最高的 8 位（像噪声基线）===")
    for rate, k, on in sorted(stats)[-8:]:
        print("  %3d   %.3f    %.3f" % (k, rate, on))

    print("\n=== 最低 6 位的开关序列（前 120 帧）===")
    for rate, k, on in sorted(stats)[:6]:
        col = "".join(str(bits[f][k]) for f in range(min(120, frames)))
        print("  bit %3d (翻转 %.3f 按下 %.3f): %s" % (k, rate, on, col))


if __name__ == "__main__":
    main()
