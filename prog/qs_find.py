# -*- coding: utf-8 -*-
"""在 qs_scan 快照里做「坐标值定向搜索」：找出数值接近给定目标点的三元组候选。

用法:
    py -u ../prog/qs_find.py <snap.json> --x -7.746 --z -2.665 [--tol 0.4] [--yband -3.4 -2.0]
                             [--top 60] [--out ..\.cap\qs_find.json]

输出按「与目标点的距离」升序，并打印地址所在的相邻群（同段镜像会成簇）。
"""
import json
import math
import sys


def afloat(name, d=None):
    if name in sys.argv:
        return float(sys.argv[sys.argv.index(name) + 1])
    return d


def main():
    p = sys.argv[1]
    tx = afloat("--x", 0.0)
    tz = afloat("--z", 0.0)
    tol = afloat("--tol", 0.4)
    y0, y1 = afloat("--yband", -1e9), None
    if y0 is None:
        y0, y1 = -1e9, 1e9
    if "--yband" in sys.argv:
        i = sys.argv.index("--yband")
        y0, y1 = float(sys.argv[i + 1]), float(sys.argv[i + 2])
    top = int(afloat("--top", 60))
    d = json.load(open(p, encoding="utf-8"))
    pts = d["pts"]
    print("[snap] pid=%s pts=%d" % (d.get("pid"), len(pts)))
    hits = []
    for it in pts:
        h, x, y, z = it
        if not (y0 <= y <= y1):
            continue
        # 目标点可能落在 x 轴槽或 z 轴槽（轴序会互换），两种都试
        d1 = math.hypot(x - tx, z - tz)
        d2 = math.hypot(x - tz, z - tx)
        dm = min(d1, d2)
        if dm <= tol:
            hits.append((dm, int(h), x, y, z, "xz" if d1 <= d2 else "zx"))
    hits.sort()
    print("[hits] %d 条 (tol=%.2f, yband=[%.2f,%.2f])" % (len(hits), tol, y0, y1))
    for dm, h, x, y, z, tag in hits[:top]:
        print("  0x%x  d=%6.3f  (%8.3f,%7.3f,%8.3f)  %s" % (h, dm, x, y, z, tag))
    # 地址簇统计（按 64KB 分桶）
    buckets = {}
    for dm, h, x, y, z, tag in hits:
        buckets.setdefault(h >> 16, []).append(h)
    print("\n[clusters] 64KB 分桶 %d 个" % len(buckets))
    for b, hs in sorted(buckets.items(), key=lambda kv: -len(kv[1]))[:12]:
        print("  base 0x%x  n=%d  %s" % (b << 16, len(hs),
                                          " ".join("0x%x" % h for h in sorted(hs)[:6])))
    out = None
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
        json.dump({"src": p, "target": [tx, tz], "tol": tol,
                   "hits": [{"addr": hex(h), "d": dm, "x": x, "y": y, "z": z, "tag": tag}
                            for dm, h, x, y, z, tag in hits]},
                  open(out, "w"), indent=1)
        print("[saved] %s" % out)


if __name__ == "__main__":
    main()
