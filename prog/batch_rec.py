# -*- coding: utf-8 -*-
"""把 prog/decode_pvp5.py 的 peel() 逻辑套到 LocalRecord 上，逐条统计记录形态。

已确认（见第二十一章草稿）：
  .pvp 的 top.f3 = 70545 B，当 protobuf 解得 6 个 f1/w2 子消息，
  每个子消息是 `0a <varint L> <L 字节>`，用 peel() 剥包装后才能拿到 body。
  LocalRecord 的 top.3 含 4 个 {1: stream, 2: n, 6: float32 时间戳} 块。

本脚本：对 63 个 LocalRecord 批量做「块级解析 → 剥包装 → 记录切分」，
统计每文件的块数 / 记录数 / 首字节分布，确认格式是否全场一致。
"""
import io, os, sys, glob, collections
sys.path.insert(0, os.path.abspath("."))

def rv(b, i):
    s = 0; r = 0
    while i < len(b):
        c = b[i]; i += 1
        r |= (c & 0x7F) << s; s += 7
        if not (c & 0x80):
            break
    return r, i

def parse(b):
    """纯 wire 解析：wire2 一律返回 bytes，不做子消息判定。"""
    out = []; i = 0
    while i < len(b):
        try:
            tag, i = rv(b, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if w == 0:
            v, i = rv(b, i); out.append((f, 0, v))
        elif w == 2:
            L, i = rv(b, i)
            if i + L > len(b):
                out.append((f, 2, b[i:])); break
            out.append((f, 2, b[i:i+L])); i += L
        elif w == 5:
            out.append((f, 5, b[i:i+4])); i += 4
        elif w == 1:
            out.append((f, 1, b[i:i+8])); i += 8
        else:
            break
    return out

def peel(b):
    """一路剥 `0a <L>` 单包装，返回最内层 body。"""
    while len(b) >= 2 and b[0] == 0x0A:
        L, i = rv(b, 1)
        if i + L != len(b):
            break
        b = b[i:]
    return b

def count_timestamps(items):
    return sum(1 for f, w, v in items if f == 6 and w == 5)

def split_records(body):
    """按 `\\x00\\x00` 切（decode_rec5/decode_rec6 里实测最接近 n2 的规则）。"""
    parts = [p for p in body.split(b"\x00\x00") if p]
    return parts

rows = []
for fp in sorted(glob.glob("../.cap/rec/LocalRecord/*")):
    raw = io.open(fp, "rb").read()
    top = parse(raw)
    blocks = [(f, v) for f, w, v in top if f == 3]
    if not blocks:
        rows.append((os.path.basename(fp), len(raw), 0, 0, 0, {})); continue
    inner = parse(blocks[0][1])
    subs = [(f, v) for f, w, v in inner if f == 1 and w == 2]
    nts = 0; nrec = 0; firsts = collections.Counter()
    for f, v in subs:
        it = parse(v)
        nts += count_timestamps(it)
        stream = b""
        n2 = 0
        for f2, w2, v2 in it:
            if f2 == 1 and w2 == 2 and not stream:
                stream = v2
            elif f2 == 2 and w2 == 0:
                n2 = v2
        body = peel(stream)
        recs = split_records(body)
        nrec += len(recs)
        for r in recs:
            firsts[r[0]] += 1
    rows.append((os.path.basename(fp), len(raw), len(subs), nts, nrec, dict(firsts)))

print("%-24s %8s %5s %6s %6s  %s" % ("file", "size", "blk", "ts", "rec", "first-byte top3"))
for r in rows[:14]:
    top3 = sorted(r[5].items(), key=lambda kv: -kv[1])[:3]
    print("%-24s %8d %5d %6d %6d  %s" % (r[0], r[1], r[2], r[3], r[4], top3))
print("... 共 %d 个文件" % len(rows))

tot_blk = sum(r[2] for r in rows); tot_ts = sum(r[3] for r in rows); tot_rec = sum(r[4] for r in rows)
print("\n合计：块 %d / 时间戳 %d / 记录 %d" % (tot_blk, tot_ts, tot_rec))
agg = collections.Counter()
for r in rows: agg.update(r[5])
print("首字节汇总 top12:", agg.most_common(12))
bad = [r[0] for r in rows if r[2] == 0 or r[4] == 0]
print("解析失败的文件：%d 个 %s" % (len(bad), bad[:5]))
