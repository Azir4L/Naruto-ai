# -*- coding: utf-8 -*-
"""查「x 从 +6.96 跳到 -7.74」到底是什么。

`_an56.py` 发现 752/836 次进墙的跳变 >2.0，其中最大一批是 **dm≈14.7**
（x 从 +6.96 直接到 -7.74 / 从 -6.94 到 +7.68）—— 那是 2×7.74 = 整个场地宽，
不可能是走动或前冲。三种可能：
  A. 真的换边（被打飞到对面墙）
  B. `transform` 读到了对面的 actor（self/opp 地址串了）
  C. 复位/重开后地址复用

本脚本把每一处 dm>10 的现场（前后 4 拍）逐条打出来，看 self/opp 是否互换、
`pos_ok`/`jump` 字段是什么、以及 t 是否连续。
"""
import glob
import json
import os
import sys

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")


def rows(pat):
    out = []
    for fp in sorted(glob.glob(os.path.join(CAP, pat))):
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
    return out


def main():
    pat = sys.argv[1] if len(sys.argv) > 1 else "*lockfix*.jsonl"
    rs = rows(pat)
    eps = {}
    for r in rs:
        eps.setdefault(r.get("ep"), []).append(r)

    print("=== 每个 ep 的 ep 边界与 x 范围 ===")
    for ep, seq in sorted(eps.items(), key=lambda kv: (kv[0] is None, kv[0])):
        seq.sort(key=lambda r: r.get("t") or 0)
        xs = [r["loc"]["self"][0] for r in seq
              if isinstance(r.get("loc"), dict) and r["loc"].get("self")]
        if not xs:
            continue
        print("  ep=%-3s n=%-5d t=%d..%d  x min=%6.2f max=%6.2f  |x|>7 的 %d"
              % (ep, len(seq), seq[0].get("t"), seq[-1].get("t"),
                 min(xs), max(xs), sum(1 for v in xs if abs(v) > 7.0)))

    print()
    print("=== dm>10 的现场（前 6 处，各带前后 3 拍）===")
    shown = 0
    for ep, seq in sorted(eps.items(), key=lambda kv: (kv[0] is None, kv[0])):
        seq.sort(key=lambda r: r.get("t") or 0)
        for i in range(1, len(seq)):
            a, b = seq[i - 1], seq[i]
            la, lb = a.get("loc"), b.get("loc")
            if not (isinstance(la, dict) and isinstance(lb, dict)):
                continue
            if not (la.get("self") and lb.get("self")):
                continue
            dm = abs(lb["self"][0] - la["self"][0])
            if dm <= 10:
                continue
            lo = max(0, i - 3)
            hi = min(len(seq), i + 3)
            print("--- ep=%s  i=%d  dm=%.2f ---" % (ep, i, dm))
            for k in range(lo, hi):
                r = seq[k]
                l = r.get("loc") or {}
                s = l.get("self")
                o = l.get("opp")
                mark = " <<<" if k == i else ""
                print("   t=%-5s %-9s why=%-11s pos_ok=%-5s jump=%7.3f "
                      "self=(%6.2f,%6.2f,%6.2f) opp=(%6.2f,%6.2f,%6.2f)%s"
                      % (r.get("t"), r.get("aname"), r.get("why") or "-",
                         r.get("pos_ok"), float(r.get("jump") or 0.0),
                         s[0] if s else 0, s[1] if s else 0, s[2] if s else 0,
                         o[0] if o else 0, o[1] if o else 0, o[2] if o else 0,
                         mark))
            shown += 1
            if shown >= 6:
                return


if __name__ == "__main__":
    main()
