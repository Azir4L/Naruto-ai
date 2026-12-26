# -*- coding: utf-8 -*-
"""rec_verdict.py —— 判定「录像里到底有没有动作信息」的决定性检验。

检验 1：145 的 args[1] 序列与 499 的 frame 序列是否同源（若是，145 只是帧心跳）
检验 2：同一 type 在两场完全不同对局里的数值分布是否几乎相同（若是，是静态配置表）
检验 3：type 115 / 673 的 args 是否逐字相同（若是，是写死的属性表）
用法：py -u prog/rec_verdict.py
"""
import os, struct, glob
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


def load(path):
    data = open(path, "rb").read()
    f3 = [v for (f, w, v) in parse(data) if f == 3 and w == 2]
    if not f3:
        return []
    return [v for (f, w, v) in parse(f3[0]) if f == 1 and w == 2]


def recs_of(seg):
    """宽松：所有 (1,p,1,type) 头 + args。"""
    v = vs_all(peel(seg))
    heads = [(i, v[i + 1], v[i + 3]) for i in range(len(v) - 3)
             if v[i] == 1 and v[i + 1] in (1, 2) and v[i + 2] == 1]
    out = []
    for k, (hi, p, t) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(v)
        a = v[hi + 4:end]
        while a and a[-1] == 0:
            a = a[:-1]
        out.append((p, t, tuple(a)))
    return out


def main():
    files = sorted(glob.glob(".cap/rec/*.pvp")) + sorted(glob.glob(".cap/rec/*.bin"))
    bag = {}
    for f in files:
        segs = load(f)
        allr = []
        for s in segs:
            allr.extend(recs_of(s))
        bag[os.path.basename(f)] = allr
        print("[load] %-14s segs=%d recs=%d" % (os.path.basename(f), len(segs), len(allr)))

    names = list(bag)
    # ---- 检验 1：145 的 args[1] 与 499 的 frame 是否同一序列 ----
    print("\n=== 检验 1：145 vs 499 帧号同源性 ===")
    for n in names:
        f145 = [a[1] for (p, t, a) in bag[n] if t == 145 and len(a) >= 2]
        f499 = [a[1] for (p, t, a) in bag[n] if t == 499 and len(a) >= 2]
        print("  %-14s 145 n=%d %s | 499 n=%d %s" %
              (n, len(f145), f145[:12], len(f499), f499[:12]))
        inter = len(set(f145) & set(f499))
        print("     交集 %d个  (若≈min(len) 则是同一帧号源的两种写法)" % inter)

    # ---- 检验 2：跨对局的 type 分布相似度 ----
    print("\n=== 检验 2：type 分布跨对局是否同构（同构=纯结构，不同构=含对局信息）===")
    for n in names:
        c = Counter(t for (p, t, a) in bag[n])
        tot = float(sum(c.values()))
        print("  %-14s %s" % (n, [(t, round(v / tot, 3)) for t, v in c.most_common(8)]))

    # ---- 检验 3：非 499 事件的 args 是否逐字相同 ----
    print("\n=== 检验 3：非499事件的 args 是否跨对局逐字相同（相同=静态表）===")
    for t in (115, 673, 144, 131, 130, 387, 388, 1, 2, 0, 29):
        sig = {}
        for n in names:
            args = [a for (p, tt, a) in bag[n] if tt == t]
            sig[n] = Counter(args)
        allargs = set()
        for c in sig.values():
            allargs |= set(c)
        print("  type=%-4d 两文件 args 种类 %s" % (t, {n: len(c) for n, c in sig.items()}))
        for n in names:
            print("      %-14s %s" % (n, list(sig[n].items())[:6]))

    # ---- 检验 4：499 的 args 长度分布（若多数是 4 元，说明纯帧同步无输入）----
    print("\n=== 检验 4：499 args 长度分布 ===")
    for n in names:
        c = Counter(len(a) for (p, t, a) in bag[n] if t == 499)
        tot = float(sum(c.values()))
        print("  %-14s %s" % (n, [(k, round(v / tot, 3)) for k, v in c.most_common(8)]))


if __name__ == "__main__":
    main()
