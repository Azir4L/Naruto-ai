# -*- coding: utf-8 -*-
"""解 LocalRecordList_JueDou_<OWNER_UID> 索引（1194 B）—— 判游戏自己是否知道这些录像。

如果索引里带「对局时间 / 双方角色 / 胜负 / 引用哪个文件」，说明游戏有完整的录像列表，
能自己找到并重放 → 我们要做的只是「进录像界面点播放」，然后沿用现有内存管线读 obs。
"""
import collections
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def varints(b):
    out, i, n = [], 0, len(b)
    while i < n:
        v, s, j = 0, 0, 0
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                break
        out.append(v)
    return out


def walk(b, depth=0, path="top"):
    items, consumed = parse(b)
    if not items:
        vs = varints(b)
        txt = []
        try:
            txt = [b.decode("utf-8")]
        except Exception:
            txt = []
        print("%s%s: %d B  varint %d %s %s"
              % ("  " * depth, path, len(b), len(vs), vs[:20], txt[:1]))
        return
    print("%s%s: %d B  %d 项  消耗 %d" % ("  " * depth, path, len(b), len(items), consumed))
    for i, (f, w, v) in enumerate(items[:40]):
        if w == 2 and len(v) > 8:
            sub, sc = parse(v)
            if sub and sc > len(v) * 0.6:
                walk(v, depth + 1, "%s.f%d" % (path, f))
                continue
            try:
                s = v.decode("utf-8")
                if s.isprintable():
                    print("%s  f%d/w2 str %r" % ("  " * depth, f, s))
                    continue
            except Exception:
                pass
            print("%s  f%d/w2 bytes %d B  %s" % ("  " * depth, f, len(v), v[:24].hex()))
        elif w == 2:
            try:
                s = v.decode("utf-8")
                if s.isprintable():
                    print("%s  f%d/w2 str %r" % ("  " * depth, f, s))
                    continue
            except Exception:
                pass
            print("%s  f%d/w2 bytes %d B  %s" % ("  " * depth, f, len(v), v[:24].hex()))
        else:
            print("%s  f%d/w%d = %s" % ("  " * depth, f, w, v))


def main():
    rec_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cap", "rec")
    owner_uid = os.environ.get("NRT_OWNER_UID")
    fp = os.path.join(rec_dir, "LocalRecordList_JueDou_" + owner_uid) if owner_uid else ""
    if not fp or not os.path.exists(fp):
        cand = [f for f in os.listdir(rec_dir) if "LocalRecordList" in f]
        if not cand:
            print("没有索引文件")
            return
        fp = os.path.join(rec_dir, cand[0])
    b = io.open(fp, "rb").read()
    print("文件 %s  %d B\n" % (os.path.basename(fp), len(b)))
    walk(b)


if __name__ == "__main__":
    main()
