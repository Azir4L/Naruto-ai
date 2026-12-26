# -*- coding: utf-8 -*-
"""带值域守卫与位移上下限的 Q32 快照差分。

相比 qs_diff.py 追加：
  1) 两次快照的值都必须落在合理值域（默认 |v|<30），把 1e9 / 2^30 这类噪声踢掉；
  2) 位移 d 必须落在 [--min, --max] 内，避免超大跳变；
  3) 支持按「值对」聚簇，同值镜像副本会成组出现（方便一次拿到整块结构）。

用法:
    py -u ../prog/qs_diff2.py <A.json> <B.json> [--min 0.3] [--max 20] [--lim 30]
                               [--top 40] [--out ..\.cap\qs_diff2.json]
"""
import json
import math
import sys


def f(name, d):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else d


def load(p):
    d = json.load(open(p, encoding="utf-8"))
    m = {}
    for it in d["pts"]:
        m[int(it[0])] = (float(it[1]), float(it[2]), float(it[3]))
    return m, d.get("pid")


def main():
    A, pidA = load(sys.argv[1])
    B, pidB = load(sys.argv[2])
    mn, mx = f("--min", 0.3), f("--max", 20.0)
    lim = f("--lim", 30.0)
    top = int(f("--top", 40))
    common = set(A) & set(B)
    rows = []
    rej_val = rej_d = 0
    for a in common:
        p1, p2 = A[a], B[a]
        if max(abs(v) for v in p1) > lim or max(abs(v) for v in p2) > lim:
            rej_val += 1
            continue
        d = math.hypot(p2[0] - p1[0], p2[2] - p1[2])
        if d < mn or d > mx:
            rej_d += 1
            continue
        rows.append((d, a, p1, p2))
    rows.sort(reverse=True)
    print("[pid] A=%s B=%s common=%d  值域剔除 %d  位移剔除 %d  保留 %d"
          % (pidA, pidB, len(common), rej_val, rej_d, len(rows)))
    for d, a, p1, p2 in rows[:top]:
        print("  0x%x  d=%6.3f  (%7.3f,%6.3f,%7.3f) -> (%7.3f,%6.3f,%7.3f)"
              % (a, d, p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]))

    # 按「B 快照值」聚簇
    byb = {}
    for d, a, p1, p2 in rows:
        byb.setdefault((round(p2[0], 2), round(p2[2], 2)), []).append((a, d, p1))
    print("\n[clusters by B value] %d 组（n>=2 列出）" % len(byb))
    for k, v in sorted(byb.items(), key=lambda kv: -len(kv[1]))[:15]:
        if len(v) < 2:
            continue
        print("  B=(%7.2f,%7.2f) n=%d  d≈%.2f  %s"
              % (k[0], k[1], len(v), v[0][1],
                 " ".join("0x%x" % x[0] for x in v[:8])))

    # 按段聚簇
    seg = {}
    for d, a, p1, p2 in rows:
        seg.setdefault(a >> 20, []).append(a)
    print("\n[clusters by 1MB page] %d 组（n>=2 列出）" % len(seg))
    for b, hs in sorted(seg.items(), key=lambda kv: -len(kv[1]))[:12]:
        if len(hs) < 2:
            continue
        print("  page 0x%x  n=%d  %s" % (b << 20, len(hs),
                                         " ".join("0x%x" % h for h in sorted(hs)[:8])))

    if "--out" in sys.argv:
        op = sys.argv[sys.argv.index("--out") + 1]
        json.dump({"pidA": pidA, "pidB": pidB,
                   "moved": [{"addr": hex(a), "d": d, "a": list(p1), "b": list(p2)}
                             for d, a, p1, p2 in rows]},
                  open(op, "w"), indent=1)
        print("\n[saved] %s (%d)" % (op, len(rows)))


if __name__ == "__main__":
    main()
