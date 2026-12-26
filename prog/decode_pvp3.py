# -*- coding: utf-8 -*-
"""decode_pvp3.py —— .pvp 的 top.f3/w2（70545 B）是帧流，找它的记录边界。

已知：
    .pvp  top.f3/w2 = 70545 bytes，头 0aada201 0aa9a201 00000101 01900102ca0000010101f303...
    LocalRecord 的块0 field1 = 13073 bytes，头 0000050101910100640201f30300100140000000019201...
    两者都以 `00000101 01...f303` 这类字节串出现 → 同源编码。

LocalRecord 的 split(b"\\x00\\x00") 切出 689 条、首字节只有 15 种 —— 已经是强证据。
本脚本把 f3 用同一套规则切，看是否也得到「小字母表首字节」。
而且 f3 前 6 字节 `0aada2010aa9a201` 是两个 varint 长度前缀（0x2aad=10925, 0x2aa9=10921），
说明它内部是「长度前缀 + 子消息」，可以靠 varint 精确切分 ——
这比 LocalRecord 的 `\\x00\\x00` 猜测可靠得多。
"""
import os
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_rec import rv
from decode_rec3 import raw_parse


def varint_records(s, maxn=200):
    """反复「varint 长度 L + L 字节」，看能否恰好吃完。"""
    i, n, out = 0, len(s), []
    while i < n and len(out) < maxn:
        try:
            L, j = rv(s, i)
        except Exception:
            return out, i, n, "varint fail"
        if L > n or j + L > n:
            return out, i, n, "L=%d 越界" % L
        out.append(s[j:j + L])
        i = j + L
    return out, i, n, "ok" if i == n else "剩 %d" % (n - i)


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else ".cap/rec/pvp1.bin"
    b = open(p, "rb").read()
    top = raw_parse(b)
    f3 = [v for f, w, v in top if f == 3 and w == 2][0]
    print("[file] %s  top.f3 = %d bytes" % (os.path.basename(p), len(f3)))
    print("  head 48: %s" % f3[:48].hex())

    # 顶层试试 protobuf
    try:
        items = raw_parse(f3)
        print("\n  f3 当 protobuf 解析: %d 个 field" % len(items))
        for f, w, v in items[:12]:
            if w == 0:
                print("     f%d/w0 = %d" % (f, v))
            elif w == 2:
                print("     f%d/w2 = bytes[%d]  %s" % (f, len(v), v[:32].hex()))
            else:
                print("     f%d/w%d = %s" % (f, w, v[:16].hex()))
    except Exception as e:
        print("  f3 不是干净 protobuf: %s" % e)

    # \x00\x00 切分
    recs = [x for x in f3.split(b"\x00\x00") if x]
    print("\n  split(\\x00\\x00): %d 条" % len(recs))
    f0 = collections.Counter(r[0] for r in recs)
    print("     首字节 %d 种 top12: %s" % (len(f0), f0.most_common(12)))
    print("     长度 top8: %s" % collections.Counter(len(r) for r in recs).most_common(8))
    for r in recs[:8]:
        print("        %-3d %s" % (len(r), r.hex()))

    # varint 长度前缀切分（f3 内部看起来就是这种）
    print("\n  --- varint 长度前缀 ---")
    sub, i, n, msg = varint_records(f3)
    print("     切出 %d 条，%s，停在 %d/%d" % (len(sub), msg, i, n))
    if sub:
        print("     长度 top10: %s" % collections.Counter(len(x) for x in sub).most_common(10))
        for k in range(min(3, len(sub))):
            print("       [%d] len=%d  %s" % (k, len(sub[k]), sub[k][:40].hex()))
            try:
                inner = raw_parse(sub[k])
                print("            当 protobuf: %d field  %s"
                      % (len(inner), [(f, w, (v if w == 0 else len(v))) for f, w, v in inner[:8]]))
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
