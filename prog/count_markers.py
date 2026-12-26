# -*- coding: utf-8 -*-
"""决定性一步：数 `f3 03` 出现次数，与 n2 / 时间戳数对照。

在 dump_rec.py 的输出里看到 len=844 的记录内部含几十个 `01 01 f3 03 ... 01 40`，
说明 `\\x00\\x00` 切分切错了 —— 真正的记录边界是 `f3 03`。
"""
import io, os, sys, glob, collections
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
        if w == 0:
            v, i = rv(b, i); out.append((f, 0, v))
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

fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
raw = io.open(fp, "rb").read()
blk = [v for f, w, v in parse(raw) if f == 3][0]
subs = [v for f, w, v in parse(blk) if f == 1 and w == 2]
print("文件 %s  块 %d" % (os.path.basename(fp), len(subs)))

for bi, sub in enumerate(subs):
    it = parse(sub)
    stream = b""; n2 = 0; nts = 0
    for f, w, v in it:
        if f == 1 and w == 2 and not stream: stream = v
        elif f == 2 and w == 0: n2 = v
        elif f == 6 and w == 5: nts += 1
    body = peel(stream)
    c499 = body.count(b"\xf3\x03")
    c40  = body.count(b"\x01\x40")
    csep = body.count(b"\x00\x00")
    print("  块%d  body %5d B  n2=%4d  ts=%4d  `f3 03`=%4d  `01 40`=%4d  `00 00`=%4d"
          % (bi, len(body), n2, nts, c499, c40, csep))
