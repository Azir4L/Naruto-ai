# -*- coding: utf-8 -*-
"""pvp_rec5.py —— 在 varint 序列上切记录，并把 499 的 args 全貌打出来。

对比三种切分判据，用「499 帧号稠密度」当唯一裁判：
  A 贪心：任何 (1, p in {1,2}, 1, type) 都是记录头
  B 前置零：记录头前面必须有 >=1 个 0
  C 双零：记录头前面必须有 >=2 个 0（即字节层 00 00）

用法：py -u prog/pvp_rec5.py ..\.cap\rec\watch1.pvp
"""
import sys, os, struct

def peel(b):
    """剥掉一层 0a <varint L> 包装，返 body；不成立则原样返回。"""
    if len(b) < 2 or b[0] != 0x0A:
        return b
    v, i, sh = 0, 1, 0
    while i < len(b):
        c = b[i]
        v |= (c & 0x7F) << sh
        i += 1
        sh += 7
        if not (c & 0x80):
            break
    if i + v == len(b):
        return b[i:i + v]
    return b


def varints(b):
    """把 bytes 解成 [(value, byte_off, byte_len), ...]；失败返 None。"""
    out, i, n = [], 0, len(b)
    while i < n:
        start, v, sh = i, 0, 0
        while i < n:
            c = b[i]
            v |= (c & 0x7F) << sh
            i += 1
            sh += 7
            if not (c & 0x80):
                break
            if sh > 63:
                return None
        if sh > 63:
            return None
        out.append((v, start, i - start))
    return out


def rv(b, i):
    v, sh = 0, 0
    while i < len(b):
        c = b[i]
        v |= (c & 0x7F) << sh
        i += 1
        sh += 7
        if not (c & 0x80):
            return v, i
    raise ValueError("trunc")


def parse(b):
    """顶层 protobuf：返 [(field, wire, value)]。"""
    out, i = [], 0
    while i < len(b):
        k, i = rv(b, i)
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


def split_rec(vs, mode):
    """按判据切记录，返 [(p, type, args_tuple)]。"""
    heads = []
    for i in range(len(vs) - 3):
        if vs[i][0] == 1 and vs[i + 1][0] in (1, 2) and vs[i + 2][0] == 1:
            if mode in ("B", "C"):
                need = 1 if mode == "B" else 2
                if i < need:
                    continue
                if any(vs[i - k - 1][0] != 0 for k in range(need)):
                    continue
            heads.append(i)
    recs = []
    for j, i in enumerate(heads):
        end = heads[j + 1] if j + 1 < len(heads) else len(vs)
        p, typ = vs[i + 1][0], vs[i + 3][0]
        args = tuple(x[0] for x in vs[i + 4:end])
        # 尾部 0 剥掉
        while args and args[-1] == 0:
            args = args[:-1]
        recs.append((p, typ, args))
    return recs


def score(recs):
    """499 帧号稠密度：取 args 里第二个元素当帧号（args=[slot, frame, ...]）。"""
    for p in (1, 2):
        fr = [a[1] for (pp, t, a) in recs if pp == p and t == 499 and len(a) >= 2]
        if not fr:
            return 0.0, None
        u = len(set(fr))
        span = max(fr) - min(fr) + 1
        print("    499 p=%d: n=%d uni=%d range=%d..%d 稠密=%.3f" %
              (p, len(fr), u, min(fr), max(fr), u / float(span)))
    return u / float(span), None


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/watch1.pvp"
    data = open(path, "rb").read()
    top = parse(data)
    f3 = [v for (f, w, v) in top if f == 3 and w == 2][0]
    segs = [v for (f, w, v) in parse(f3) if f == 1 and w == 2]
    print("[file] %s  %d B  segs=%d" % (os.path.basename(path), len(data), len(segs)))

    for si, seg in enumerate(segs):
        body = peel(seg)
        vs = varints(body)
        if vs is None:
            print("[seg%d] varint 解码失败" % si)
            continue
        print("\n[seg%d] body=%d B  varints=%d" % (si, len(body), len(vs)))
        best = None
        for mode in ("A", "B", "C"):
            recs = split_rec(vs, mode)
            print("  判据%s: 记录 %d 条" % (mode, len(recs)))
            d = None
            for p in (1, 2):
                fr = [a[1] for (pp, t, a) in recs if pp == p and t == 499 and len(a) >= 2]
                if fr:
                    u, span = len(set(fr)), max(fr) - min(fr) + 1
                    dd = u / float(span)
                    if d is None or dd > d:
                        d = dd
                    print("     499 p=%d n=%d uni=%d %d..%d 稠密=%.3f" %
                          (p, len(fr), u, min(fr), max(fr), dd))
            if d and (best is None or d > best[1]):
                best = (mode, d, recs)
        if not best:
            continue
        mode, d, recs = best
        print("  ★ 最佳判据 %s 稠密=%.3f" % (mode, d))
        # 打印 499 的 args 长度分布 + 每种长度的样本
        by_len = {}
        for (p, t, a) in recs:
            if t == 499:
                by_len.setdefault(len(a), []).append((p, a))
        print("  499 args 长度分布: %s" % sorted((k, len(v)) for k, v in by_len.items()))
        for k in sorted(by_len)[:8]:
            print("    len=%d x%d 样本 %s" % (k, len(by_len[k]), by_len[k][:4]))
        # 非 499 的 type 分布
        from collections import Counter
        c = Counter((t, len(a)) for (p, t, a) in recs)
        print("  (type,argslen) top20: %s" % c.most_common(20))


if __name__ == "__main__":
    main()
