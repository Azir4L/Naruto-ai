# -*- coding: utf-8 -*-
"""63 个文件全扫：stream 长度 vs n2 vs 时间戳数 的比值是否稳定。

判据：
  * 若 bytes/n2 在 63 个块里几乎恒定 → 定长编码（只差压缩）
  * 若 bytes/n2 波动大 → 变长事件流（需要真正的事件语法）
  * 若 n2/ts ≈ 30/13.6 = 2.2 → n2 是 30 Hz 逻辑帧数、ts 是 13.6 Hz 快照
"""
import io
import os
import struct
import sys
import glob

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel

rows = []
for fp in sorted(glob.glob("../.cap/rec/LocalRecord/*")):
    if "List_JueDou" in fp:
        continue
    raw = io.open(fp, "rb").read()
    try:
        top = parse(raw)[0]
        blk = [v for f, w, v in top if f == 3]
        if not blk:
            continue
        blk = blk[0]
        subs = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2]
    except Exception:
        continue
    for si, sub in enumerate(subs):
        it = parse_loose(sub)
        st = [v for f, w, v in it if f == 1 and w == 2]
        n2 = [v for f, w, v in it if f == 2 and w == 0]
        ts = [v for f, w, v in it if f == 6 and w == 5]
        if not (st and n2 and ts):
            continue
        body = peel(st[0])
        rows.append((os.path.basename(fp), si, len(body), n2[0], len(ts)))

print("块数 %d" % len(rows))
print("%-24s %2s %7s %6s %5s %7s %7s" % ("文件", "块", "bytes", "n2", "ts", "B/n2", "n2/ts"))
bpn = []
nts = []
for name, si, nb, n2, nt in rows:
    r1 = nb / n2 if n2 else 0
    r2 = n2 / nt if nt else 0
    bpn.append(r1)
    nts.append(r2)
for name, si, nb, n2, nt in rows[:30]:
    print("%-24s %2d %7d %6d %5d %7.3f %7.3f" % (name, si, nb, n2, nt, nb / n2 if n2 else 0, n2 / nt if nt else 0))

print("\n=== 比值统计 ===")
for tag, arr in (("B/n2", bpn), ("n2/ts", nts)):
    arr = sorted(arr)
    n = len(arr)
    print("  %-6s min %.3f  p25 %.3f  中位 %.3f  p75 %.3f  max %.3f" %
          (tag, arr[0], arr[n // 4], arr[n // 2], arr[3 * n // 4], arr[-1]))
