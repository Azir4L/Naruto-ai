"""
mem_pick2.py —— 从 --diff 候选里用「多副本聚类 + 方向相关性」定出角色 Transform

为什么需要它
------------
`--diff` 的候选质量已经好多了（8 个），但仍然有两类干扰：
  * 同一个角色在内存里有多份镜像（Transform 本体 + TransformHierarchy 缓存矩阵
    + 物理体），它们读到的 position 完全一致；
  * 动画挂点、相机锚点也有类似形状。

两个判据叠加才稳：
  1) **多副本聚类**：把 position 几乎相同的候选归成一簇。真角色通常有 2~5 份
     镜像，UI 装饰往往只有 1 份。簇越大越可信。
  2) **方向相关性**：按住 N 再按住 S，簇内位移向量必须严格反向；E/W 必须与之
     垂直。相机只会平滑跟随不会反向，粒子各向乱飞。

用法
----
    py mem_pick2.py --json cand.json          # 从文件读候选
    py mem_pick2.py --scan                    # 现场跑一次 diff 再聚类
结果写 models/mem_locate.json。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_dir as D
import mem_locate as L
import nrt_mem as M


def cluster(addrs, series, eps=0.35):
    """
    按第一帧 position 聚类。返回 [(中心, [addr...]), ...] 按簇大小降序。

    eps 取 0.35 世界单位 —— 同一 Transform 的多份镜像读数完全相同（差 0.0001），
    而不同角色之间至少隔开一个身位（约 1.4 单位），所以 0.35 足够区分。
    """
    pts = []
    for i, a in enumerate(addrs):
        s = series[i]
        if not s:
            continue
        p = L._vec(s[0][1])
        if any(v != v for v in p):        # NaN
            continue
        pts.append((a, p, i))
    clusters = []
    for a, p, i in pts:
        placed = False
        for c in clusters:
            if L._dist(c["center"], p) <= eps:
                c["addrs"].append(a)
                c["idx"].append(i)
                placed = True
                break
        if not placed:
            clusters.append(dict(center=p, addrs=[a], idx=[i]))
    clusters.sort(key=lambda c: -len(c["addrs"]))
    return clusters


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--port", type=int, default=9708)
    ap.add_argument("--hz", type=int, default=30)
    ap.add_argument("--seconds", type=float, default=1.0)
    ap.add_argument("--top", type=int, default=24)
    args = ap.parse_args()

    pid = M.game_pid()

    # ---------------- 1) 拿候选 ----------------
    cands = []
    if args.json:
        raw = json.load(open(args.json, encoding="utf-8"))
        cands = [c["addr"] for c in raw.get("moved", [])]
    else:
        cands = L.diff_candidates(pid, move_dir=6, gap_ms=1500,
                                  min_d=3.0, max_d=60.0, limit=100)
    if not cands:
        print("没有候选地址")
        return 1
    cands = cands[:args.top]
    print("候选 %d 个" % len(cands))

    # ---------------- 2) 方向序列 ----------------
    dirs = [0, 4, 2, 6]
    seq = [(d, args.seconds) for d in dirs]
    print("方向序列 %s，每段 %.1fs" % (dirs, args.seconds))
    series, windows = D.watch_dirs(pid, cands, seq, args.port, args.hz)

    for i, a in enumerate(cands):
        if not series[i]:
            print("  %-18s 无数据" % a)

    # ---------------- 3) 聚类 ----------------
    cl = cluster(cands, series)
    print("\n按 position 聚类（eps=0.35）：")
    for c in cl[:8]:
        print("  簇大小 %d  中心 (%.2f, %.2f, %.2f)  %s" %
              (len(c["addrs"]), c["center"][0], c["center"][1], c["center"][2],
               c["addrs"][:3]))

    # ---------------- 4) 方向相关性 ----------------
    print("\n方向相关性：")
    scored = []
    for c in cl:
        # 用簇里第一份镜像做代表（同簇读数相同）
        i = c["idx"][0]
        sc, info = D.score_dir(series[i], windows, dirs)
        scored.append((sc, c, info))
        tag = "✓" if sc > -1e8 else " "
        print("  %s 簇大小 %d  %8.2f  %s" % (tag, len(c["addrs"]), sc, info))

    ok = [s for s in scored if s[0] > -1e8]
    if not ok:
        print("\n没有通过方向相关的簇")
        return 1

    # 优先「通过方向相关 且 簇越大」
    ok.sort(key=lambda s: (-s[0], -len(s[1]["addrs"])))
    best_score, best_cluster, best_info = ok[0]
    addr = best_cluster["addrs"][0]
    print("\n选中 self = %s  (score %.2f, 簇大小 %d, 速度 %s)" %
          (addr, best_score, len(best_cluster["addrs"]), best_info.get("mags")))

    cache = L.load_cache() or {}
    cache.update(dict(pid=pid, self=addr, ts=time.time(),
                      cluster_size=len(best_cluster["addrs"]),
                      mirrors=best_cluster["addrs"],
                      dir_speed=best_info.get("mags")))
    L.save_cache_obj(cache)
    print("已写入 %s" % L.CACHE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
