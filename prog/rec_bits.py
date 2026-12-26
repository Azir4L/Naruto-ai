# -*- coding: utf-8 -*-
"""假设：stream 是「每帧 N 位」的位打包输入位图。

依据：
  * 定长切的每一列取值都是 0/1/2/3（见 rec_fixed.py）→ 没有列结构
  * 字节频率 0x01:3372 / 0x00:2811 占比 47% → 大量 0/1
  * 时间戳 869 个 @13.6 Hz，stream 14679 B → 每帧 16.9 B = 135 位

判据：如果真是位打包，那么「按 135 位/帧 展开」后，每一位的 1 比例应该在
      「某几个操作键」上显著高于 0.5（按下）或显著低于 0.05（几乎不按）。
      而如果位排列错（帧长不对），每一位的比例都会趋近 0.5 或全一致。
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

fp = "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
raw = io.open(fp, "rb").read()
blk = [v for f, w, v in parse(raw) if f == 3][0]
sub = parse(blk)[0][2]
it = parse(sub)
stream = [v for f, w, v in it if f == 1 and w == 2][0]
ts = [struct.unpack("<f", v)[0] for f, w, v in it if f == 6 and w == 5]
n = len(ts)
bits_total = len(stream) * 8
print("stream %d B = %d bit  帧 %d  → %.2f bit/帧" % (len(stream), bits_total, n, bits_total / n))

for W in (16, 24, 32, 40, 48, 64, 128, 135, 136):
    per = bits_total // (n * W)
    print("  每帧 %3d 位 → 恰好用掉 %d 帧的量" % (W, per))
