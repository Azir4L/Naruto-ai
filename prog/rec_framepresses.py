# -*- coding: utf-8 -*-
"""用 schema 反解：把 body 当「一串 length-delimited FramePresses」试各种偏移。

依据 `models/nn/state_schema.json`（从 libLocalAIService.so 抽出）：
    AgentAction   = { repeated FramePresses input_by_frames = 1 }   → 0a <L> <payload>
    FramePresses  = { repeated int32 buttons = 1; repeated int32 arg = 2 }
                  → 非打包: 08 <v> / 10 <v>；打包: 0a <L> <vars> / 12 <L> <vars>

做法：对每个起始偏移 off（0..96），按 `0a <L> payload` 逐条走，
      记录「走了多少条」「用掉多少字节」「末尾剩多少」。
      能一路走到 body 末尾的那个 off 就是真记录起点。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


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


def walk_ld(body, off):
    """从 off 开始按 `0a <L> payload` 走，返回 (条数, 结束位置)。"""
    i = off
    n = 0
    while i < len(body):
        if body[i] != 0x0A:
            return n, i
        L, j = rv(body, i + 1)
        if L <= 0 or j + L > len(body):
            return n, i
        i = j + L
        n += 1
    return n, i


def parse_framepresses(p):
    """把 payload 当 FramePresses 解析，返回 (buttons[], args[], 是否干净)。"""
    i = 0
    buttons = []
    args = []
    while i < len(p):
        tag = p[i]
        f, w = tag >> 3, tag & 7
        if f not in (1, 2):
            return buttons, args, False
        i += 1
        if w == 0:
            v, i = rv(p, i)
            (buttons if f == 1 else args).append(v)
        elif w == 2:
            L, i = rv(p, i)
            if i + L > len(p):
                return buttons, args, False
            sub = p[i:i + L]
            k = 0
            while k < len(sub):
                v, k = rv(sub, k)
                (buttons if f == 1 else args).append(v)
            i += L
        else:
            return buttons, args, False
    return buttons, args, True


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    body = peel(stream)
    print("body %d B  n2=%d" % (len(body), n2))

    best = []
    for off in range(0, 97):
        n, end = walk_ld(body, off)
        if n:
            best.append((n, off, end, len(body) - end))
    best.sort(reverse=True)
    print("\n=== 按 `0a <L>` 走最好的 8 个偏移 ===")
    for n, off, end, left in best[:8]:
        print("  off=%2d  条数 %4d  结束 %5d  剩 %5d" % (off, n, end, left))

    if not best:
        print("  没有偏移能走出任何一条 —— 不是 `0a <L>` 结构")
        return

    n, off, end, left = best[0]
    print("\n=== 用最好的偏移 off=%d 抽 10 条看内容 ===" % off)
    i = off
    for k in range(10):
        if body[i] != 0x0A:
            break
        L, j = rv(body, i + 1)
        p = body[j:j + L]
        bs, ar, clean = parse_framepresses(p)
        print("  [%2d] L=%3d clean=%-5s buttons=%s args=%s" % (k, L, clean, bs[:8], ar[:8]))
        i = j + L


if __name__ == "__main__":
    main()
