# -*- coding: utf-8 -*-
"""回到根子：n2=1929 是「帧数」还是「输入数」？用时间戳数 869 反推记录结构。

块内只有 3 个字段：f1=stream(14679B) / f2=n2(1929) / f6=ts(869 个 float32, 跨度 63.9 s)。
若 869 是真帧数（13.6 Hz），那 stream 就是「每帧一条」→ 14679/869 = 16.9 B/帧。
若 1929 是事件数，那 stream 就是「每事件一条」→ 14679/1929 = 7.6 B/事件。

判据：把 stream 按 16.9 B 或 7.6 B 定长切，看哪种能让某列稳定落在 0..18（动作 id 域）。
"""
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
top = parse(raw)
blk = [v for f, w, v in top if f == 3][0]
sub = parse(blk)[0][2]
it = parse(sub)
stream = [v for f, w, v in it if f == 1 and w == 2][0]
n2 = [v for f, w, v in it if f == 2 and w == 0][0]
ts = [struct.unpack("<f", v)[0] for f, w, v in it if f == 6 and w == 5]
body = peel(stream)
print("stream %d B  n2=%d  ts=%d  跨度 %.2f s  %.2f Hz" % (len(stream), n2, len(ts), ts[-1]-ts[0], len(ts)/(ts[-1]-ts[0])))
print("body(peel 后) %d B" % len(body))

for L in (16, 17, 18, 8, 12):
    n = len(body) // L
    print("\n--- 定长 %d B → %d 条 (余 %d) ---" % (L, n, len(body) % L))
    for pos in range(min(L, 6)):
        vals = [body[i*L+pos] for i in range(n)]
        c = collections.Counter(vals)
        print("   pos%2d 唯一%3d  top %s" % (pos, len(c), c.most_common(4)))

print("\n=== 时间戳相邻差分布 ===")
d = [round(b-a, 3) for a, b in zip(ts, ts[1:])]
print(collections.Counter(d).most_common(8))
