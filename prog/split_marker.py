# -*- coding: utf-8 -*-
"""把 `f3 03 ... 01 40` 切成记录，解出中间的 <flag> <varint id> 对。"""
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
body = peel(stream)

MK = b"\xf3\x03"
recs = []
i = 0
while True:
    j = body.find(MK, i)
    if j < 0: break
    k = body.find(b"\x01\x40", j)
    if k < 0: break
    recs.append(body[j+2:k])
    i = k + 2

print("切出 %d 条记录" % len(recs))
lens = collections.Counter(len(r) for r in recs)
print("长度分布:", sorted(lens.items())[:12])

print("\n=== 前 24 条 args 原文 ===")
for i, r in enumerate(recs[:24]):
    print("%3d len=%2d  %s" % (i, len(r), r.hex(" ")))

print("\n=== 按 args 长度分组，看首字节 ===")
by = collections.defaultdict(list)
for r in recs: by[len(r)].append(r)
for L in sorted(by, key=lambda x: -len(by[x]))[:5]:
    g = by[L]
    print("len=%d n=%d  首字节 %s" % (L, len(g), collections.Counter(r[0] for r in g).most_common(6)))
    if L >= 2:
        # 第二字节起解 varint
        vs = []
        for r in g[:200]:
            try:
                v, _ = rv(r, 1); vs.append(v)
            except Exception: pass
        print("   第 2 字节起 varint: 唯一 %d 个  范围 %s~%s  top %s"
              % (len(set(vs)), min(vs) if vs else "-", max(vs) if vs else "-",
                 collections.Counter(vs).most_common(5)))
