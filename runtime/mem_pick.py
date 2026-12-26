"""
mem_pick.py —— 在同一段「静止→移动→静止」过程里同时观察几个候选地址，
用**相关性**而不是绝对值判定哪个是真身。

为什么需要它
------------
`mem_locate.py --self-only` 会给出一批「静→动→静」都合格的候选（实测 7 个）。
它们是同一角色的多个 Transform（根节点、模型节点、武器挂点…），
**在静止时全部一动不动、移动时全部一起动**，光看曲线形状分不出来。

真正的区别在于「谁是权威」：
  * 角色根节点的 pos 是**世界坐标**，移动时各轴按摇杆方向连续变化；
  * 模型/武器挂点是**局部坐标**，相对根节点偏移固定，很多情况下几乎不动，
    或者只在动作（出刀/抬手）时抖动。

所以判定看三件事：
  1. 移动窗口内的总路程 —— 根节点最大（整段位移），挂点小得多；
  2. 松手后是否停在新位置 —— 根节点停住，动画挂点会弹回原处；
  3. 与「摇杆方向」的一致性 —— 按 S（屏幕下=世界某轴负向）时，主变轴应匹配。

用法
----
    py mem_pick.py --hours 0.1                 # 自动挑一个
    py mem_pick.py --addr 0x... --addr 0x...   # 指定候选
若不给 --addr，会从 mem_locate.json 读 `candidates`（mem_locate 会把全部通过
时序验证的候选写进去）。

输出：把选中的地址写回 `models/mem_locate.json` 的 `self` 字段。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_locate as L


def watch_many(pid, addrs, port, hz, seconds, move_at, move_dir, hold):
    L.start_watch(pid, addrs, port, hz)
    rd = L.WatchReader(len(addrs), port=port)
    rd.start()
    t0 = time.time()
    while time.time() - t0 < move_at:
        time.sleep(0.05)
    import nrt_mem as M
    M.send("move %d" % move_dir)
    t1 = time.time()
    while time.time() - t1 < hold:
        time.sleep(0.05)
    M.send("release")
    t2 = time.time()
    while time.time() - t2 < seconds - move_at - hold:
        time.sleep(0.05)
    rd.stop()
    L.stop_watch()
    rd.join(timeout=2.0)
    return rd, (move_at, move_at + hold)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", action="append", default=[])
    ap.add_argument("--port", type=int, default=9707)
    ap.add_argument("--hz", type=int, default=25)
    ap.add_argument("--seconds", type=float, default=7.0)
    ap.add_argument("--move-at", type=float, default=1.6)
    ap.add_argument("--move-dir", type=int, default=4)
    ap.add_argument("--hold", type=float, default=1.6)
    ap.add_argument("--write", action="store_true", default=True)
    args = ap.parse_args()

    pid = L.M.game_pid()
    addrs = list(args.addr)
    if not addrs:
        c = L.load_cache() or {}
        addrs = c.get("candidates") or []
        if not addrs and c.get("self"):
            addrs = [c["self"]]
    if not addrs:
        L.log("没有候选地址，先跑 mem_locate.py --self-only")
        return 1
    addrs = addrs[:10]
    L.log("观察 %d 个候选，静止 %.1fs → 移动 %.1fs(方向 %d) → 静止" %
          (len(addrs), args.move_at, args.hold, args.move_dir))

    rd, win = watch_many(pid, addrs, args.port, args.hz, args.seconds,
                         args.move_at, args.move_dir, args.hold)
    if rd.err:
        L.log("读流失败: %r" % (rd.err,))

    rows = []
    for i, a in enumerate(addrs):
        sc, info = L.score_self(rd.series[i], win)
        rows.append((sc, a, info))
        L.log("  %-16s score=%8.2f  %s" % (a, sc, info))
    rows.sort(reverse=True, key=lambda r: r[0])

    ok = [r for r in rows if r[0] > -1e8]
    if not ok:
        L.log("没有合格候选")
        return 1
    best = ok[0]
    L.log("选中 %s (score %.2f, 位移 %.2f)" % (best[1], best[0], best[2].get("net", 0)))

    c = L.load_cache() or {}
    c["pid"] = pid
    c["self"] = best[1]
    c["ts"] = time.time()
    L.save_cache_obj(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
