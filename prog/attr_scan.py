# -*- coding: utf-8 -*-
"""attr_scan.py —— 判定录像到底是「按键流」还是「状态增量流」。

假设（来自 rec_verdict.py 的观察）：录像里反复出现
  17 176 39 16 | 17 175 0 4 | 17 177 0 1 | 17 174 ...
  33 176 39 16 | 33 175 0 3 | 33 177 0 1 | 33 174
形如 <obj_id> <attr_id> <value...>，obj 17/33 像两个玩家的 FighterState。

本脚本：把整个 varint 流里所有「<obj> <attr> ...」三元组抽出来，
统计每个 (obj, attr) 的值域，看有没有哪一列的取值恰好是 0..28（InputAction 的 29 个动作）。
用法：py -u prog/attr_scan.py
"""
import glob, os, struct
from collections import Counter, defaultdict


def rv(b, i):
    v, sh = 0, 0
    while i < len(b):
        c = b[i]
        v |= (c & 0x7F) << sh
        i += 1
        sh += 7
        if not (c & 0x80):
            return v, i
    raise ValueError("t")


def parse(b):
    out, i = [], 0
    while i < len(b):
        try:
            k, i = rv(b, i)
        except Exception:
            break
        f, w = k >> 3, k & 7
        if f == 0:
            break
        if w == 0:
            v, i = rv(b, i)
            out.append((f, 0, v))
        elif w == 2:
            ln, i = rv(b, i)
            out.append((f, 2, b[i:i + ln]))
            i += ln
        elif w == 5:
            out.append((f, 5, struct.unpack("<f", b[i:i + 4])[0]))
            i += 4
        elif w == 1:
            i += 8
        else:
            break
    return out


def peel(b):
    if len(b) < 2 or b[0] != 0x0A:
        return b
    v, i = rv(b, 1)
    return b[i:i + v] if i + v == len(b) else b


def vs_all(b):
    out, i = [], 0
    while i < len(b):
        try:
            v, i2 = rv(b, i)
        except Exception:
            break
        out.append(v)
        i = i2
    return out


def main():
    files = sorted(glob.glob(".cap/rec/*.pvp")) + sorted(glob.glob(".cap/rec/*.bin"))
    # 收集：obj -> attr -> [值...]（取 attr 后第一个值）
    tab = defaultdict(lambda: defaultdict(list))
    pair_cnt = Counter()
    for f in files:
        data = open(f, "rb").read()
        f3 = [v for (fld, w, v) in parse(data) if fld == 3 and w == 2]
        if not f3:
            continue
        for seg in [v for (fld, w, v) in parse(f3[0]) if fld == 1 and w == 2]:
            v = vs_all(peel(seg))
            for i in range(len(v) - 2):
                o, a, x = v[i], v[i + 1], v[i + 2]
                # 只取「小 obj id（<64）+ 中等 attr（100..400）」的组合
                if o < 64 and 100 <= a <= 400:
                    tab[o][a].append(x)
                    pair_cnt[(o, a)] += 1

    print("=== (obj, attr) 出现次数 top 30 ===")
    for (o, a), c in pair_cnt.most_common(30):
        print("   obj=%-3d attr=%-4d  x%d" % (o, a, c))

    print("\n=== 每个 (obj,attr) 的值域 ===")
    for o in sorted(tab):
        for a in sorted(tab[o]):
            vals = tab[o][a]
            if len(vals) < 5:
                continue
            u = sorted(set(vals))
            print("   obj=%-3d attr=%-4d n=%-5d 唯一=%-3d 范围=%d..%d  top=%s" %
                  (o, a, len(vals), len(u), min(u), max(u), Counter(vals).most_common(6)))
            # 命中 InputAction 0..28 的判据
            if max(u) <= 28 and len(u) >= 8:
                print("      ★★ 值域全落在 0..28（InputAction 的 29 个动作）")


if __name__ == "__main__":
    main()
