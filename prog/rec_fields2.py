# -*- coding: utf-8 -*-
"""块内 871 项到底是 1×stream + 1×n2 + 869×ts 还是别的？按 f/w 分组数次数与长度。"""
import io, os, sys, collections
sys.path.insert(0, os.path.abspath("."))

def rv(b, i):
    s=0; r=0
    while i < len(b):
        c=b[i]; i+=1; r |= (c & 0x7F) << s; s += 7
        if not (c & 0x80): break
    return r, i

def parse(b):
    out=[]; i=0
    while i < len(b):
        try: tag, i = rv(b, i)
        except Exception: break
        f, w = tag >> 3, tag & 7
        if w == 0: v, i = rv(b, i); out.append((f, 0, v))
        elif w == 2:
            L, i = rv(b, i)
            if i + L > len(b): out.append((f, 2, b[i:])); break
            out.append((f, 2, b[i:i+L])); i += L
        elif w == 5: out.append((f, 5, b[i:i+4])); i += 4
        elif w == 1: out.append((f, 1, b[i:i+8])); i += 8
        else: break
    return out

fp = "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
raw = io.open(fp, "rb").read()
top = parse(raw)
blk = [v for f, w, v in top if f == 3][0]
inner = parse(blk)
print("top.f3 内层 %d 项，全是 f1/w2" % len(inner))

sub = inner[0][2]
it = parse(sub)
print("块0 内层 %d 项" % len(it))
c = collections.Counter((f, w) for f, w, v in it)
for (f, w), n in sorted(c.items()):
    vals = [(len(v) if isinstance(v, (bytes, bytearray)) else v) for f2, w2, v in it if f2 == f and w2 == w]
    if isinstance(vals[0], int):
        print("  f%d w%d × %5d   varint min=%s max=%s" % (f, w, n, min(vals), max(vals)))
    else:
        print("  f%d w%d × %5d   bytes min=%s max=%s" % (f, w, n, min(vals), max(vals)))

print("\n=== 全部 f=1/2/6 之外的项 ===")
other = [(f, w, v) for f, w, v in it if f not in (1, 2, 6)]
print("共 %d 项" % len(other))
for f, w, v in other[:8]:
    print("  f%d w%d  %s" % (f, w, (v.hex(" ") if isinstance(v, (bytes, bytearray)) else v)))

print("\n=== f=5 (float32) 与 f=6 的时间戳对照 ===")
f5 = [v for f, w, v in it if f == 5]
f6 = [v for f, w, v in it if f == 6]
print("  f5 × %d, f6 × %d" % (len(f5), len(f6)))
import struct
if f5:
    ts5 = [struct.unpack("<f", x)[0] for x in f5[:6]]
    print("  f5 前 6:", [round(t, 3) for t in ts5])
if f6:
    ts6 = [struct.unpack("<f", x)[0] for x in f6[:6]]
    print("  f6 前 6:", [round(t, 3) for t in ts6])
