# -*- coding: utf-8 -*-
"""贴墙率 73.8% 的逐段归因：每一段贴墙是由什么动作带进去的。

对照 `_an55.py` 的结论（lockfix 已经比 tfpos2 好很多，但贴墙仍 73.8%），
本脚本回答「谁把角色推到墙上的」：
  1. 贴墙段的**起始拍**前一拍是什么动作；
  2. 从非贴墙到贴墙的那一次跳变有多大（跳变 >2.0 = 连招前冲/技能冲刺）；
  3. 贴墙段内主要发什么动作（是不是全被 move_* 占满）。
"""
import glob
import json
import os
import sys

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
SPAN = 7.743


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
    # 按 ep 切
    eps = {}
    for r in rs:
        eps.setdefault(r.get("ep"), []).append(r)
    entry = {}          # 进墙时的前一拍动作
    jumps = []
    inside = {}
    for ep, seq in sorted(eps.items(), key=lambda kv: (kv[0] is None, kv[0])):
        seq.sort(key=lambda r: r.get("t") or 0)
        prev_wall = False
        prev = None
        for r in seq:
            loc = r.get("loc") if isinstance(r.get("loc"), dict) else {}
            me = loc.get("self")
            if not me:
                continue
            wall = abs(me[0]) > 7.0
            if wall and not prev_wall:
                a = (prev.get("aname") if prev else None) or "None"
                entry[a] = entry.get(a, 0) + 1
                if prev and prev.get("loc") and prev["loc"].get("self"):
                    dm = abs(me[0] - prev["loc"]["self"][0])
                    jumps.append((round(dm, 2), a, round(prev["loc"]["self"][0], 2),
                                  round(me[0], 2)))
            if wall:
                a = r.get("aname") or "None"
                inside[a] = inside.get(a, 0) + 1
            prev_wall = wall
            prev = r

    print("=== 进墙的前一拍动作（n=%d 次进墙）===" % sum(entry.values()))
    for k, v in sorted(entry.items(), key=lambda kv: -kv[1])[:12]:
        print("   %-12s %4d" % (k, v))
    jumps.sort(reverse=True)
    print("=== 进墙那次跳变（top 15）===")
    for j in jumps[:15]:
        print("   dm=%5.2f  prev=%-10s  x %6.2f -> %6.2f  %s"
              % (j[0], j[1], j[2], j[3], "<- 连招/技能前冲" if j[0] > 2.0 else ""))
    print("=== 跳变分布 ===")
    print("   >2.0 的 %d / %d" % (sum(1 for j in jumps if j[0] > 2.0), len(jumps)))
    print("=== 贴墙期间的动作分布 ===")
    tot = sum(inside.values()) or 1
    for k, v in sorted(inside.items(), key=lambda kv: -kv[1])[:12]:
        print("   %-12s %5d  (%.1f%%)" % (k, v, 100.0 * v / tot))


if __name__ == "__main__":
    main()
