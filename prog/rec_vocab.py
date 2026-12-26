# -*- coding: utf-8 -*-
"""把 <flag> <id> 序列对齐到时间戳，并给 id 建词典。

已知：记录 = `<flag 0..6> <varint id 0..126>`，`f3 03` 开头、`01 40` 结尾。
待定：
  1. flag=1 / flag=2 是不是玩家 1 / 玩家 2？
  2. id 的取值域是否稳定跨文件？（若稳定 → 就是动作 id）
  3. 时间戳数（869）> 记录数（569）→ 时间戳是每帧、记录是每「有输入」的帧？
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

MK = b"\xf3\x03"

def recs_of(body):
    out = []; i = 0
    while True:
        j = body.find(MK, i)
        if j < 0: break
        k = body.find(b"\x01\x40", j)
        if k < 0: break
        args = body[j+2:k]
        if len(args) >= 2:
            try:
                v, _ = rv(args, 1)
                out.append((args[0], v))
            except Exception: pass
        i = k + 2
    return out

agg = collections.Counter()
flagagg = collections.Counter()
files = sorted(glob.glob("../.cap/rec/LocalRecord/*"))
for fp in files:
    raw = io.open(fp, "rb").read()
    try:
        blk = [v for f, w, v in parse(raw) if f == 3][0]
        subs = [v for f, w, v in parse(blk) if f == 1 and w == 2]
    except Exception:
        continue
    for sub in subs:
        it = parse(sub)
        stream = b""
        for f, w, v in it:
            if f == 1 and w == 2 and not stream: stream = v
        if not stream: continue
        for fl, i in recs_of(peel(stream)):
            flagagg[fl] += 1
            agg[i] += 1

print("=== flag 分布（%d 个文件）===" % len(files))
for k, v in sorted(flagagg.items()):
    print("  flag=%d  %6d 次  (%.1f%%)" % (k, v, 100.0 * v / sum(flagagg.values())))

print("\n=== id 分布（共 %d 个唯一值）===" % len(agg))
for k, v in sorted(agg.items(), key=lambda kv: -kv[1])[:40]:
    print("  id=%3d  %6d" % (k, v))
