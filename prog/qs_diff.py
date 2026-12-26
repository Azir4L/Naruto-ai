# -*- coding: utf-8 -*-
"""对两个 qs_scan 快照做差分，找出「坐标发生明显位移」的候选。

用法:
    py -u ../prog/qs_diff.py <A.json> <B.json> [--min 0.8] [--top 40] [--out ..\.cap\qs_diff.json]
地址是三元组首槽 (-1 = x 那一槽)，值与 qs_scan 输出一致：每项 (addr_int, x, y, z)。
"""
import json
import math
import sys


def arg(name, d, cast=float):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else d


def load(p):
    d = json.load(open(p, encoding="utf-8"))
    m = {}
    for it in d["pts"]:
        a = it[0] if isinstance(it, (list, tuple)) else it["addr"]
        x, y, z = (it[1], it[2], it[3]) if isinstance(it, (list, tuple)) else (it["x"], it["y"], it["z"])
        m[int(a)] = (float(x), float(y), float(z))
    return m, d.get("pid")


def main():
    A, pidA = load(sys.argv[1])
    B, pidB = load(sys.argv[2])
    mn = arg("--min", 0.8)
    top = int(arg("--top", 40, int))
    common = set(A) & set(B)
    rows = []
    for a in common:
        x1, y1, z1 = A[a]
        x2, y2, z2 = B[a]
        d = math.hypot(x2 - x1, z2 - z1)
        if d >= mn:
            rows.append((d, a, A[a], B[a]))
    rows.sort(reverse=True)
    print("[pid] A=%s B=%s  common=%d  moved>=%.2f  %d" % (pidA, pidB, len(common), mn, len(rows)))
    for d, a, p1, p2 in rows[:top]:
        print("  0x%x  d=%7.3f  (%8.3f,%7.3f,%8.3f) -> (%8.3f,%7.3f,%8.3f)"
              % (a, d, p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]))
    out = arg("--out", None, str)
    if out:
        json.dump({"pidA": pidA, "pidB": pidB,
                   "moved": [{"addr": hex(a), "d": d, "a": list(p1), "b": list(p2)}
                             for d, a, p1, p2 in rows]},
                  open(out, "w"), indent=1)
        print("[saved] %s (%d)" % (out, len(rows)))
    # 同值分组：镜像副本会以相同数值成组出现，便于识别
    groups = {}
    for d, a, p1, p2 in rows:
        groups.setdefault((round(p1[0], 3), round(p1[2], 3), round(p2[0], 3), round(p2[2], 3)), []).append(a)
    print("\n[groups] 同值镜像组 %d 个（size>=2 列出）" % len(groups))
    for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:10]:
        if len(v) >= 2:
            print("  (%s)->(%s)  n=%d  %s" % (k[:2], k[2:], len(v), " ".join("0x%x" % a for a in v[:6])))


if __name__ == "__main__":
    main()
