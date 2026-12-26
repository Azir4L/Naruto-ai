# -*- coding: utf-8 -*-
"""按 varint 层面的帧分隔切出真实记录，产出 `<player> <act_id>` 时间序列。

从 pvp_deep.py 的实际 hex 看清了记录边界（varint 视角）：
    ... 0 0 | 1 1 1 499 0 <act> 1 64 0 0 0 | 0 | 1 2 1 499 0 <act> 1 64 0 0 0 | 0 | ...
    段落分隔 = 连续两个 0（varint 里的 0,0）
    记录内容 = `1 <player> 1 499 0 <act_id> 1 64` 后跟若干个 0

判据：
  (a) 切出的记录中，`act_id` 应该在 1..~40，且**随对局推进而分布变化**
  (b) `player` 应该只有两个值（1/2 或 0/1）
  (c) 记录总数应与文件里的记录数吻合（`.pvp` 约 330/段）

输出：每段的 `(player, act_id)` 序列 + act_id 直方图。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def varints(b):
    out = []
    i = 0
    n = len(b)
    while i < n:
        v, s, j = 0, 0, 0
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                break
        out.append(v)
    return out


def split_frames(vals):
    """按「连续两个 0」切帧，丢掉全 0 段。"""
    frames = []
    cur = []
    for v in vals:
        if v == 0 and cur and cur[-1] == 0:
            # 连续两个 0 → 收尾（去掉尾部多余的 0）
            while cur and cur[-1] == 0:
                cur.pop()
            if cur:
                frames.append(cur)
            cur = []
        else:
            cur.append(v)
    if cur:
        while cur and cur[-1] == 0:
            cur.pop()
        if cur:
            frames.append(cur)
    return frames


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/pvp1.bin"
    raw = io.open(fp, "rb").read()
    top = parse(raw)[0]
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]

    segs = []
    i = 0
    while i < len(f3) and f3[i] == 0x0A:
        L, j = rv(f3, i + 1)
        segs.append(f3[j:j + L])
        i = j + L

    total = 0
    for k, s in enumerate(segs):
        # 剥一层 0a <L>
        L, j = rv(s, 1)
        inner = s[j:j + L] if j + L == len(s) else s
        vals = varints(inner)
        frames = split_frames(vals)
        total += len(frames)
        print("段%d  %6dB  varint %5d  帧 %4d" % (k, len(inner), len(vals), len(frames)))

    print("\n合计帧 %d\n" % total)

    # 详看段 0
    L, j = rv(segs[0], 1)
    inner = segs[0][j:j + L]
    vals = varints(inner)
    frames = split_frames(vals)
    print("=== 段0 前 30 帧原文（varint）===")
    for n, fr in enumerate(frames[:30]):
        print("  [%2d] %-46s len=%d" % (n, fr, len(fr)))

    print("\n=== 段0 帧长分布 ===")
    print("  %s" % collections.Counter(len(f) for f in frames).most_common(12))

    # 尝试解码 player / act
    print("\n=== 尝试解码 (player, act) ===")
    pat = collections.Counter()
    for fr in frames:
        # 找 499 的位置：act 通常在 499 之后
        if 499 in fr:
            k = fr.index(499)
            after = fr[k + 1:]
            pat[tuple(after[:3])] += 1
    print("  499 之后 3 个值 top12: %s" % pat.most_common(12))

    # 看「第一个元素」的分布
    print("\n=== 帧首元素分布 ===")
    print("  %s" % collections.Counter(f[0] for f in frames if f).most_common(10))
    print("\n=== 帧内 499 前一个元素分布 ===")
    print("  %s" % collections.Counter(f[f.index(499) - 1] for f in frames if 499 in f and f.index(499) > 0).most_common(10))


if __name__ == "__main__":
    main()
