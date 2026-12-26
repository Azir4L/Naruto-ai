# -*- coding: utf-8 -*-
"""单块内看 (flag, id) 序列与时间戳的关系：是不是两条交替的输入流？"""
import io, os, sys, struct, collections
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

def peel(b):
    while len(b) >= 2 and b[0] == 0x0A:
        L, i = rv(b, 1)
        if i + L != len(b): break
        b = b[i:]
    return b

fp = "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
raw = io.open(fp, "rb").read()
blk = [v for f, w, v in parse(raw) if f == 3][0]
sub = [v for f, w, v in parse(blk) if f == 1 and w == 2][0]
it = parse(sub)
stream = [v for f, w, v in it if f == 1 and w == 2][0]
ts = [struct.unpack("<f", v)[0] for f, w, v in it if f == 6 and w == 5]
body = peel(stream)

MK = b"\xf3\x03"; END = b"\x01\x40"
recs = []; i = 0
while True:
    j = body.find(MK, i)
    if j < 0: break
    k = body.find(END, j)
    if k < 0: break
    a = body[j+2:k]
    if len(a) >= 2:
        try:
            v, _ = rv(a, 1); recs.append((a[0], v))
        except Exception: pass
    i = k + 2

print("记录 %d 条 / 时间戳 %d 个" % (len(recs), len(ts)))
print("时间戳前 8:", [round(t, 2) for t in ts[:8]])
print("时间戳后 4:", [round(t, 2) for t in ts[-4:]])
print()
print("=== (flag, id) 前 70 条 ===")
for i in range(0, min(70, len(recs)), 10):
    print("  " + "  ".join("f%d:%d" % (fl, ii) for fl, ii in recs[i:i+10]))

print("\n=== 只看前 200 条里 flag 序列（是否交替）===")
seq = [fl for fl, _ in recs[:200]]
print(" ", " ".join(str(x) for x in seq))
runs = 1
for a, b in zip(seq, seq[1:]):
    if a != b: runs += 1
print("  切换次数 %d / %d  → 平均段长 %.2f" % (runs - 1, len(seq) - 1, (len(seq) - 1) / max(1, runs - 1)))
