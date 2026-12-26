# -*- coding: utf-8 -*-
"""_an26 -- stick_reset / atk_hold 的成因归因（dps4 4557 拍）。

要回答两个问题：
1. 448 次 stick_reset（9.8% 的拍）到底是「贴墙推不动」还是「技能动画还没解锁」？
2. 1278 拍 atk_hold 与 HOLD_TICKS 表算出来的理论值 739 差 539 拍，多在哪？
"""
import io, json
from collections import Counter, defaultdict

P = "../.cap/teach-1108-165407-dps4.jsonl"
rows = []
with io.open(P, encoding="utf-8") as f:
    for ln in f:
        ln = ln.strip()
        if ln:
            try:
                rows.append(json.loads(ln))
            except Exception:
                pass
rows.sort(key=lambda r: (r.get("ep", 0), r.get("t", 0)))
print("rows", len(rows))

SPAN_X = 7.743
def selfx(r):
    loc = r.get("loc") or {}
    s = loc.get("self")
    return s[0] if s else None

# ---- 1) stick_reset 前 1~3 拍的动作与位置 ----
idx = {}
for i, r in enumerate(rows):
    idx[(r.get("ep", 0), r.get("t", 0))] = i

prev_acts = Counter()
near_wall = 0
total = 0
hold_after_reset = 0
examples = []
for i, r in enumerate(rows):
    if r.get("why") != "stick_reset":
        continue
    total += 1
    # 前 1 拍动作
    if i >= 1:
        prev_acts[rows[i-1].get("aname") or "?"] += 1
        if i >= 2 and rows[i-1].get("aname") == "still":
            prev_acts["<still←" + str(rows[i-2].get("aname"))] += 1
    x = selfx(r)
    if x is not None and abs(x) > SPAN_X - 0.9:
        near_wall += 1
    if len(examples) < 12:
        examples.append((r.get("ep"), r.get("t"), rows[i-1].get("aname") if i else None,
                         None if x is None else round(x, 2),
                         round(r.get("loc", {}).get("dist") or -1, 2)))
print("\n== stick_reset 共 %d，其中 |x|>%.1f（贴墙 0.9 身位内）%d (%.0f%%)"
      % (total, SPAN_X - 0.9, near_wall, 100.0 * near_wall / max(1, total)))
print("前 1 拍动作:", dict(prev_acts.most_common(12)))
for e in examples:
    print("   ep=%s t=%s prev=%-8s x=%-7s dist=%s" % e)

# ---- 2) atk_hold 段长分布 + 段前动作 ----
run_len = []
run_head = []
cur = 0
head = None
for r in rows:
    if r.get("why") == "atk_hold":
        cur += 1
        if cur == 1:
            head = r.get("aname")
    else:
        if cur:
            run_len.append(cur)
            run_head.append(head)
        cur = 0
if cur:
    run_len.append(cur); run_head.append(head)
print("\n== atk_hold 段数 %d  总拍 %d" % (len(run_len), sum(run_len)))
c = Counter(run_len)
print("段长分布:", dict(sorted(c.items())))
print("段首动作 (按段数):", dict(Counter([h for h in run_head if h]).most_common(12)))
by_head = defaultdict(list)
for L, h in zip(run_len, run_head):
    by_head[h].append(L)
print("按段首动作的平均段长/最大:")
for h, v in sorted(by_head.items(), key=lambda kv: -sum(kv[1])):
    print("   %-8s n=%-3d mean=%.1f max=%d sum=%d" % (h, len(v), sum(v)/len(v), max(v), sum(v)))
