# -*- coding: utf-8 -*-
"""按 00 00 切记录，看段长与末尾 2 字节是否为 CRC。

已知线索：
  * 块头里有逐字节重复的单元，末尾 2 字节在各块不同（43 5e / ff c4 / 8a 66 / 6c 4f / e1 9e）
    → 像 CRC16
  * `00 00` 在头 40 字节里出现 2 次，间隔 16~22 字节 → 像记录分隔符
  * 3 字节 motif `01 00 00` 713 次、`01 f3 03` 569 次、`01 40 00` 569 次

判据：若 00 00 是分隔符，则段长应集中在少数值，且每段末 2 字节应随内容变化。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import parse, parse_loose, peel


def crc16_ccitt(data, init=0xFFFF, poly=0x1021):
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def crc16_modbus(data, init=0xFFFF, poly=0xA001):
    crc = init
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ poly if (crc & 1) else crc >> 1
    return crc


def main():
    fp = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/LocalRecord/2026_11_08T20_12_21"
    raw = io.open(fp, "rb").read()
    blk = [v for f, w, v in parse(raw)[0] if f == 3][0]
    sub = [v for f, w, v in parse(blk)[0] if f == 1 and w == 2][0]
    it = parse_loose(sub)
    stream = [v for f, w, v in it if f == 1 and w == 2][0]
    n2 = [v for f, w, v in it if f == 2 and w == 0][0]
    body = peel(stream)

    segs = body.split(b"\x00\x00")
    print("body %d B  n2=%d  按 00 00 切出 %d 段" % (len(body), n2, len(segs)))
    lens = collections.Counter(len(s) for s in segs)
    print("段长分布 top12: %s" % lens.most_common(12))
    print("段长 min=%d max=%d" % (min(lens), max(lens)))

    print("\n=== 前 16 段全文 ===")
    for i, s in enumerate(segs[:16]):
        print("  [%2d] len=%3d  %s" % (i, len(s), s.hex(" ")))

    print("\n=== 末 2 字节是否像 CRC：对长度 14/16/18/20 的段验三种算法 ===")
    for L in (14, 16, 18, 20, 22):
        cand = [s for s in segs if len(s) == L][:400]
        if len(cand) < 20:
            continue
        hit = {"ccitt(all-2)": 0, "ccitt(all-2)|init0": 0, "modbus(all-2)": 0, "modbus(all-2)|init0": 0}
        for s in cand:
            payload, tail = s[:-2], s[-2:]
            v_be = (tail[0] << 8) | tail[1]
            v_le = (tail[1] << 8) | tail[0]
            if crc16_ccitt(payload) in (v_be, v_le):
                hit["ccitt(all-2)"] += 1
            if crc16_ccitt(payload, init=0) in (v_be, v_le):
                hit["ccitt(all-2)|init0"] += 1
            if crc16_modbus(payload) in (v_be, v_le):
                hit["modbus(all-2)"] += 1
            if crc16_modbus(payload, init=0) in (v_be, v_le):
                hit["modbus(all-2)|init0"] += 1
        print("  L=%d n=%d  %s" % (L, len(cand), hit))


if __name__ == "__main__":
    main()
