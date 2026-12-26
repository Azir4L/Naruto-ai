# -*- coding: utf-8 -*-
"""比较多个块的头部/尾部，找共同前缀 —— 若存在说明记录从固定头之后开始。"""
import io, os, sys, glob
sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel

def head_of(body, n=48):
    return body[:n].hex(" ")

blocks = []
for fp in sorted(glob.glob("../.cap/rec/LocalRecord/*"))[:8]:
    if "List_JueDou" in fp: continue
    raw = io.open(fp, "rb").read()
    try:
        blk = [v for f,w,v in parse(raw)[0] if f == 3][0]
        subs = [v for f,w,v in parse(blk)[0] if f == 1 and w == 2]
    except Exception:
        continue
    for si, sub in enumerate(subs[:2]):
        it = parse_loose(sub)
        st = [v for f,w,v in it if f == 1 and w == 2]
        if not st: continue
        body = peel(st[0])
        blocks.append((os.path.basename(fp), si, body))

print("=== 各块头 48 B ===")
for name, si, b in blocks:
    print("%-24s %d  %s" % (name, si, head_of(b)))

print("\n=== 各块尾 32 B ===")
for name, si, b in blocks:
    print("%-24s %d  %s" % (name, si, b[-32:].hex(" ")))

print("\n=== 各块长度 & 前 4 字节是否相同 ===")
for name, si, b in blocks:
    print("%-24s %d  len=%6d  first4=%s" % (name, si, len(b), b[:4].hex(" ")))

# 逐字节比对：有多少块的同一位置字节相同
n = min(len(b) for _,_,b in blocks)
print("\n=== 位置一致性（%d 块，头 %d 字节）===" % (len(blocks), min(n,80)))
for i in range(min(n, 80)):
    vals = set(b[i] for _,_,b in blocks)
    if len(vals) == 1:
        print("  off %2d: %02x  (全部相同)" % (i, list(vals)[0]))
