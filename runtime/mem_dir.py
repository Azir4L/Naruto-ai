"""
mem_dir.py —— 用「摇杆方向 ↔ 内存速度向量」的相关性定位角色 Transform

为什么换这个方法
----------------
`mem_locate.py` 用「静止段不抖 + 移动段有位移」判据，实测会两类误判：
  * `--diff` 出来的候选常常是临时对象，读取时已经被 Unity 堆重分配，
    表现是「静止段 jitter 高达 6.0、net=0、drift=11.9」；
  * 相机/动画挂点在静止时确实不抖，移动时也确实在动，光看形状分不开。

真正的指纹是**方向性**：按住 N 再按住 S，真身的位移向量必须严格反向；
按住 E，位移必须与 N/S 垂直。相机只会平滑跟随、不会因为你先按 N 后按 S
就原地反向；特效粒子更是各向乱飞。

场地尺寸（社区资料 + 实测内存读数一致）
--------------------------------------
  * X 轴约 10 个身位，实测世界坐标 x ∈ [-8.2, +8.2]
  * Y 轴（深度，Unity 里是 z）约 4 个身位，实测 z ∈ [-3.5, +3.5]
  * 高度是 Unity 的 y，地面在 -3 附近，跳跃能到 +1
这组边界本身就是极强的过滤器：相机矩阵和粒子的分量动辄几十上百。

用法
----
    py mem_dir.py                       # 从 mem_locate.json 的 candidates 里挑
    py mem_dir.py --addr 0x... --addr 0x...
    py mem_dir.py --seconds 1.2         # 每段时长
结果写回 models/mem_locate.json 的 self 字段（保留 pid 与 candidates）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_locate as L
import nrt_mem as M

# 场地边界：x 十身位、z 四身位、y 是高度（地面约 -3）
AX, AZ = 9.5, 5.0
YLO, YHI = -6.5, 2.5

# 方向索引 → 期望的世界速度符号（按 8 向表：0=N 1=NE 2=E 3=SE 4=S 5=SW 6=W 7=NW）
# 实测：N 使 z 增大、S 使 z 减小、E 使 x 增大、W 使 x 减小。
# （屏幕上方 = 世界 z 正向，屏幕右方 = 世界 x 正向；这条映射由本次标定确认。）
DIR_VEC = {
    0: (0.0, 0.0, +1.0),
    4: (0.0, 0.0, -1.0),
    2: (+1.0, 0.0, 0.0),
    6: (-1.0, 0.0, 0.0),
}


def log(m):
    print(m, flush=True)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _norm(a):
    return _dot(a, a) ** 0.5


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _in_arena(p):
    return abs(p[0]) < AX and abs(p[2]) < AZ and YLO < p[1] < YHI


def watch_dirs(pid, addrs, seq, port=9708, hz=30, settle=0.30):
    """
    按 seq=[(dir, seconds), ...] 依次按住摇杆，同时采内存。

    返回 (series, windows)：windows[i] = (t_start, t_end) 对应该段。
    """
    ok = L.start_watch(pid, addrs, port, hz)
    if not ok:
        log("    警告：nrtunity 未在超时内开始推流，继续但数据可能不可靠")
    rd = L.WatchReader(len(addrs), port=port)
    rd.start()
    time.sleep(0.4)

    t0 = time.time()
    windows = []
    for d, secs in seq:
        ts = time.time() - t0
        M.send("move %d" % d)
        time.sleep(secs)
        M.send("release")
        te = time.time() - t0
        windows.append((ts, te))
        time.sleep(settle)

    time.sleep(0.2)
    rd.stop()
    L.stop_watch()
    rd.join(timeout=2.0)
    if rd.err:
        log("    读流错误: %r" % (rd.err,))
    return rd.series, windows


def mean_velocity(series, win):
    """窗口内的平均速度向量（世界单位/秒）"""
    ts, te = win
    pts = [(t, L._vec(p)) for t, p in series if ts <= t <= te]
    if len(pts) < 4:
        return None
    dt = pts[-1][0] - pts[0][0]
    if dt <= 1e-6:
        return None
    return tuple(c / dt for c in _sub(pts[-1][1], pts[0][1]))


def score_dir(series, windows, dirs):
    """
    方向相关性打分。

    要求（全都满足才给分）：
      1) 每段速度模长 > 0.8（真的在动）
      2) 每段速度方向与期望方向同号：cos > 0.65
      3) 段间模长比例 < 2.2（移动速度稳定，不是瞬移/特效）
      4) 全程落在场地内
    """
    vs = [mean_velocity(series, w) for w in windows]
    if any(v is None for v in vs):
        return -1e9, {"why": "no-samples"}

    mags = [_norm(v) for v in vs]
    if min(mags) < 0.8:
        return -1e9, {"why": "too-slow", "mags": [round(m, 2) for m in mags]}
    if max(mags) / max(1e-6, min(mags)) > 2.2:
        return -1e9, {"why": "unstable", "mags": [round(m, 2) for m in mags]}

    cos_all = []
    for v, d in zip(vs, dirs):
        exp = DIR_VEC[d]
        c = _dot(v, exp) / max(1e-6, _norm(v))
        cos_all.append(c)
        if c < 0.65:
            return -1e9, {"why": "wrong-dir", "cos": [round(x, 2) for x in cos_all],
                          "mags": [round(m, 2) for m in mags]}

    pts = L._pts(series)
    bad = sum(0 if _in_arena(p) else 1 for p in pts)
    if bad > len(pts) * 0.05:
        return -1e9, {"why": "out-of-arena", "bad": bad, "n": len(pts)}

    score = sum(cos_all) * min(mags)
    return score, {"cos": [round(c, 3) for c in cos_all],
                   "mags": [round(m, 2) for m in mags],
                   "speed": round(sum(mags) / len(mags), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", action="append", default=[])
    ap.add_argument("--port", type=int, default=9708)
    ap.add_argument("--hz", type=int, default=30)
    ap.add_argument("--seconds", type=float, default=1.2)
    ap.add_argument("--seq", default="0,4,2")
    ap.add_argument("--top", type=int, default=12)
    args = ap.parse_args()

    pid = M.game_pid()
    addrs = list(args.addr)
    cache = L.load_cache() or {}
    if not addrs:
        addrs = cache.get("candidates") or []
        if not addrs and cache.get("self"):
            addrs = [cache["self"]]
    if not addrs:
        log("没有候选地址：先跑 py mem_locate.py --self-only")
        return 1
    addrs = addrs[:args.top]

    dirs = [int(x) for x in args.seq.split(",")]
    seq = [(d, args.seconds) for d in dirs]
    log("观察 %d 个候选，方向序列 %s，每段 %.1fs" % (len(addrs), dirs, args.seconds))

    series, windows = watch_dirs(pid, addrs, seq, args.port, args.hz)

    rows = []
    for i, a in enumerate(addrs):
        sc, info = score_dir(series[i], windows, dirs)
        rows.append((sc, a, info))
        log("  %-18s %8.2f  %s" % (a, sc, info))
    rows.sort(reverse=True, key=lambda r: r[0])

    ok = [r for r in rows if r[0] > -1e8]
    if not ok:
        log("没有通过方向相关性检验的候选")
        return 1
    best = ok[0]
    log("")
    log("选中 self = %s   (score %.2f, 速度 %s)" % (best[1], best[0], best[2].get("mags")))

    cache["pid"] = pid
    cache["self"] = best[1]
    cache["ts"] = time.time()
    cache["dir_map"] = {str(k): v for k, v in DIR_VEC.items()}
    L.save_cache_obj(cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
