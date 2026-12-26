# -*- coding: utf-8 -*-
"""为什么 41% 的帧贴在墙上：逐局看「一局开始到贴墙」的时间线。

约束：只看**单个文件**（多文件合并会让 ep 号撞车，上一版 `_an57.py` 就是这么错的）。
输出每一局：
  · 前 25 拍逐拍（t / 动作 / x / dist / why）
  · 首次 |x|>7.0 的时刻、前一拍动作、那一跳的位移
  · 之后 x 是否再也回不到 |x|<3
"""
import glob
import json
import os
import sys

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")


def load_one(pat):
    fps = sorted(glob.glob(os.path.join(CAP, pat)))
    if not fps:
        raise SystemExit("no file for %s" % pat)
    fp = fps[-1]
    out = []
    for line in open(fp, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if isinstance(o, dict):
            out.append(o)
    return fp, out


def main():
    pat = sys.argv[1] if len(sys.argv) > 1 else "*195255-lockfix*.jsonl"
    fp, rs = load_one(pat)
    print("file %s  rows %d" % (os.path.basename(fp), len(rs)))
    eps = {}
    for r in rs:
        eps.setdefault(r.get("ep"), []).append(r)
    for ep, seq in sorted(eps.items(), key=lambda kv: (kv[0] is None, kv[0])):
        seq.sort(key=lambda r: r.get("t") or 0)
        first = None
        for i, r in enumerate(seq):
            loc = r.get("loc") if isinstance(r.get("loc"), dict) else {}
            me = loc.get("self")
            if me and abs(me[0]) > 7.0:
                first = i
                break
        print()
        print("=== ep=%s  n=%d  首次贴墙 i=%s/%d ===" % (ep, len(seq), first, len(seq)))
        for i, r in enumerate(seq[:25]):
            l = r.get("loc") or {}
            s, o = l.get("self"), l.get("opp")
            print("  %2d t=%-4s %-9s why=%-11s x=%6.2f oz=%6.2f d=%5.2f"
                  % (i, r.get("t"), r.get("aname"), (r.get("why") or "-"),
                     s[0] if s else 0, o[2] if o else 0,
                     l.get("dist") if l.get("dist") is not None else -1))
        if first:
            a = seq[max(0, first - 1)]
            b = seq[first]
            la = a.get("loc") or {}
            lb = b.get("loc") or {}
            print("  >>> 进墙: prev=%-9s  x %6.2f -> %6.2f  (dm=%.2f)  why=%s"
                  % (a.get("aname"),
                     la["self"][0] if la.get("self") else 0,
                     lb["self"][0] if lb.get("self") else 0,
                     abs((lb["self"][0] if lb.get("self") else 0)
                         - (la["self"][0] if la.get("self") else 0)),
                     b.get("why") or "-"))
        # 之后回到 |x|<3 的次数
        back = 0
        if first is not None:
            for r in seq[first:]:
                l = r.get("loc") or {}
                s = l.get("self")
                if s and abs(s[0]) < 3.0:
                    back += 1
        print("  进墙后 |x|<3 的帧数 %s / %s" % (back, len(seq) - (first or 0)))


if __name__ == "__main__":
    main()
