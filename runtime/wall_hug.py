# -*- coding: utf-8 -*-
"""WALL_HUG_ANALYSIS.md 的数据支撑脚本。

用法（在 runtime/ 下）：
    py wall_hug.py                     # 分析 .cap 里最新的本次采集
    py wall_hug.py --glob "teach-1104-*main1*"

回答三个问题：
1. 角色有多少时间贴在板边？最长连续贴多久？
2. 贴边是谁造成的 —— 我方走不出去，还是对手站在我走不到的地方？
3. 贴边时到底在按什么键、这些键有没有真的让它动？
"""
import argparse
import glob
import json
import math
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
SPAN = 7.743        # field_bounds 实测可达上限 |x|
TOL = 0.30


def load(pattern):
    rows = []
    for p in sorted(glob.glob(os.path.join(CAP, pattern))):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if (r.get("loc") or {}).get("self"):
                rows.append(r)
    return rows


def uv(p):
    return p[0], (p[1] + p[2]) / math.sqrt(2.0)


def run(rows):
    n = len(rows)
    if n < 50:
        print("样本太少（%d）" % n)
        return
    xs = [r["loc"]["self"][0] for r in rows]
    oxs = [r["loc"]["opp"][0] for r in rows]
    ds = [r["loc"]["dist"] for r in rows]
    wall = [abs(abs(x) - SPAN) < TOL for x in xs]
    out = [abs(o) > SPAN for o in oxs]

    longest = cur = 0
    for w in wall:
        cur = cur + 1 if w else 0
        longest = max(longest, cur)

    print("=== 1. 贴边时间 ===")
    print("总 %d 步（%.1f 秒 @10Hz）" % (n, n / 10.0))
    print("贴边 %d 步 = %.1f%%，最长连续 %d 步（%.1f 秒）"
          % (sum(wall), 100.0 * sum(wall) / n, longest, longest / 10.0))

    print("\n=== 2. 贴边的原因 ===")
    mut = sum(1 for w, o in zip(wall, out) if w and o) / max(1, sum(wall))
    n_out = sum(out)
    print("对手站在我走不到的地方（|x|>%.2f）: %d 步 = %.0f%%"
          % (SPAN, n_out, 100.0 * n_out / n))
    both = [w and o for w, o in zip(wall, out)]
    print("  其中「我也被压在墙边」: %d 步 = %.0f%%"
          % (sum(both), 100.0 * sum(both) / max(1, n_out)))
    # 对手在墙外时，射程还够不够
    if n_out:
        for rng, nm in [(3.9, "c3c2"), (3.3, "c3a"), (2.7, "c1a"), (1.8, "skill1")]:
            cov = sum(1 for d, o in zip(ds, out) if o and d <= rng)
            print("  对手在墙外时射程够 %.1f（%-6s）: %.0f%%"
                  % (rng, nm, 100.0 * cov / n_out))

    print("\n=== 3. 贴边时在按什么 ===")
    cnt = defaultdict(int)
    ok = defaultdict(int)
    for a, b in zip(rows, rows[1:]):
        an = a["aname"]
        cnt[an] += 1
        moved = (abs(a["loc"]["self"][0] - b["loc"]["self"][0])
                 + abs(a["loc"]["self"][1] - b["loc"]["self"][1])
                 + abs(a["loc"]["self"][2] - b["loc"]["self"][2])) > 0.05
        if moved:
            ok[an] += 1
    for an, c in sorted(cnt.items(), key=lambda kv: -kv[1])[:8]:
        print("  %-9s %5d 次，真的动了 %5d 次 = %2.0f%%"
              % (an, c, ok[an], 100.0 * ok[an] / max(1, c)))

    # 真正有害的不是「贴墙」，而是「贴墙 + 按方向键 + 完全没位移」：
    # 这种样本才教给 BC「撞墙是对的」。贴墙只要能打出伤害就没问题。
    stuck = 0
    for a, b in zip(rows, rows[1:]):
        if not a["aname"].startswith("move_"):
            continue
        if abs(abs(a["loc"]["self"][0]) - SPAN) >= 1.0:
            continue
        d3 = (abs(a["loc"]["self"][0] - b["loc"]["self"][0])
              + abs(a["loc"]["self"][1] - b["loc"]["self"][1])
              + abs(a["loc"]["self"][2] - b["loc"]["self"][2]))
        if d3 < 0.05:
            stuck += 1

    wp = 100.0 * sum(wall) / n
    print("")
    print("=== 4. 判读 ===")
    print("贴边 %.0f%% / 最长连续 %d 步 / 墙边空转 %.1f%%（%d 步）"
          % (wp, longest, 100.0 * stuck / n, stuck))
    if wp < 25.0 and longest < 60:
        print("  → 健康。")
    elif stuck / n < 0.05:
        print("  → 贴边偏高但**不空转**：训练场里对手常靠在板边，"
              "在墙边开打是真实且有效的策略，不算缺陷。")
    else:
        print("  → 墙边空转占比过高，需要继续修走位。")
    print("贴边时段中 %.0f%% 同时是「对手在板外」（那部分画面 BC 学不到有效走位）。"
          % (100.0 * mut))
    print("对照基线：修复前 main1 贴边 50%%、最长 458 步、空转 14.4%%。")

    return {"n": n, "wall_pct": 100.0 * sum(wall) / n, "longest": longest,
            "opp_out_pct": 100.0 * n_out / n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="teach-1104-*main1*.jsonl")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run(load(args.glob))
    if args.json and res:
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
