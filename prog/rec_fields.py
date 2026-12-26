# -*- coding: utf-8 -*-
"""块里到底有哪些字段？把 f1/f2/f6 之外的都列出来，看输入数据是否另有栖身处。"""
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
print("=== 顶层字段 ===")
for f, w, v in top:
    if w == 2: print("  f%d w2 len=%d" % (f, len(v)))
    else: print("  f%d w%d v=%s" % (f, w, v))

blk = [v for f, w, v in top if f == 3][0]
inner = parse(blk)
print("\n=== top.f3 内层字段（%d 项）===" % len(inner))
c = collections.Counter((f, w) for f, w, v in inner)
for (f, w), n in sorted(c.items()):
    print("  f%d w%d × %d" % (f, w, n))

sub = [v for f, w, v in inner if f == 1 and w == 2][0]
it = parse(sub)
print("\n=== 块0 内层字段（%d 项）===" % len(it))
c2 = collections.Counter((f, w) for f, w, v in it)
for (f, w), n in sorted(c2.items()):
    lens = [len(v) for f2, w2, v in it if f2 == f and w2 == w]
    print("  f%d w%d × %d   长度 min=%s max=%s" % (f, w, n, min(lens) if lens else "-", max(lens) if lens else "-"))

print("\n=== 非 f1/f2/f6 的字段原文前 6 个 ===")
k = 0
for f, w, v in it:
    if f in (1, 2, 6): continue
    print("  f%d w%d  %s" % (f, w, v.hex(" ") if isinstance(v, bytes) else v))
    k += 1
    if k >= 6: break
