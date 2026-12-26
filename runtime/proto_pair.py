# -*- coding: utf-8 -*-
"""proto_pair.py —— 成对采集官方 `FighterState`，直接产出可训练的 obs。

为什么必须成对
--------------
官方 AI 的输入是 `AgentInferState{time_left, self_state, oppo_state}`（见
`models/nn/state_schema.json`），我们自己的 `fs_obs.build(self_st, opp_st)`
也要两个。只跟一个地址采到的是「某一个角色的一段」，配不成对。

实战里同时存在的活对象不止两个（训练教官 3v3，换人后旧的还在内存里衰减），
所以每拍都要做**配对决策**：这两个里哪个是我方？

配对判据（按可靠性排序）
------------------------
1. **我方 = `char_id` 属于阵容里自己那一组**。`models/lineup.json` 记着一号
   侠隐佐助 / 二号忍战带土 / 三号暴怒带土。实测 resource id：
      侠隐佐助 90464 → skill1_name 前缀 "904640"…
      忍战带土 90114 / 暴怒带土 90110
   但实战里还会出现 90211001 / 90110001 / 90024001 这类**训练教官专用 ID**，
   所以不能写死 white-list。改用下面的动态判据。
2. **对手 hp 会掉、我方 hp 也可能会掉** —— 单看 hp 不足以分边。
3. **`skill1_name` 三连唯一标识一个角色**（`(9021102, 9021103, 9021104)`）。
   同一个 char_id 的 name 三连在一局内稳定，不同角色不同。
4. **谁在被我方操作**：本采集器**不注入动作**（纯观战），分边靠
   「`distance_from_left` 变化幅度」—— 我方在场地里走动，位移方差显著大于
   站着挨打的木桩。这是最稳的一条，实测 `L` 跨度 `-0.25~15.25`。

用法
----
    py proto_pair.py --dur 180 --wait 1800        # 蹲守，测到战斗自动采
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import nrtread as NR
import relaunch as R

import proto_find as PF
import proto_live2 as PL
import proto_fast as FX
import fs_obs as FO


def _num(v):
    """proto 里同一 field 出现多次时 decode_fighter 会给 list。取第一个能转 float 的。"""
    if isinstance(v, list):
        for x in v:
            try:
                return float(x)
            except Exception:
                continue
        return None
    try:
        return float(v)
    except Exception:
        return None


def _names_key(d):
    return (str(d.get("skill1_name")), str(d.get("skill2_name")),
            str(d.get("skill3_name")))


def collect_pair(rd, sch, objs, dur, hz, f, ep, quiet=False):
    """对给定对象集合做轮转采集，每拍配一次对。

    返回采到的 (self, opp) 对数。
    """
    dt = 1.0 / max(1.0, hz)
    t0 = time.time()
    addrs = [o["addr"] for o in objs]
    hist = {a: [] for a in addrs}     # 每个地址的 L 序列（判「谁在动」）
    n = 0
    while time.time() - t0 < dur:
        ts = time.time()
        cur = {}
        for a in addrs:
            d, k = FX.dec_fast(rd, a, sch, span=2600)
            if d and k >= 18 and d.get("hp") is not None:
                cur[a] = d
                L = _num(d.get("distance_from_left"))
                if L is not None:
                    hist[a].append(L)
                    if len(hist[a]) > 40:
                        del hist[a][0]
        # 重新发现（换人/平移）
        if len(cur) < 2:
            more = FX.find_all_live(rd, sch, ticks=3, gap=0.20, quiet=True)
            for o in more:
                if o["addr"] not in addrs:
                    addrs.append(o["addr"])
                    hist[o["addr"]] = []
                    if not quiet:
                        print("[pair]   新增对象 0x%x" % o["addr"], flush=True)
        if len(cur) >= 2:
            # 分边：位移方差大的那个是我方
            def var(a):
                h = hist[a]
                if len(h) < 4:
                    return -1.0
                m = sum(h) / len(h)
                return sum((x - m) ** 2 for x in h) / len(h)
            ranked = sorted(cur.keys(), key=lambda a: -var(a))
            me, op = ranked[0], ranked[1]
            # 守卫：自我和对手的 name 三连不能相同（同一个对象被解成两份）
            if _names_key(cur[me]) != _names_key(cur[op]) or me == op:
                vec, info = FO.build(cur[me], cur[op])
                ok, why = FO.check(vec)
                if ok:
                    rec = {
                        "t": round(ts - t0, 3), "ep": ep,
                        "self_addr": hex(me), "opp_addr": hex(op),
                        "self_id": cur[me].get("char_id"),
                        "opp_id": cur[op].get("char_id"),
                        "dist": round(info.get("dist_raw", 0.0), 4),
                        "obs": [round(float(v), 5) for v in vec],
                    }
                    # 关键原始字段也留下（未来补维度不用重采）
                    for side, d in (("s", cur[me]), ("o", cur[op])):
                        for k2 in FX.SCALARS:
                            if k2 in d:
                                rec["%s_%s" % (side, k2)] = d[k2]
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    n += 1
                    if n % 30 == 0:
                        f.flush()
        sl = dt - (time.time() - ts)
        if sl > 0:
            time.sleep(sl)
    if not quiet:
        print("[pair]   本局 %d 对" % n, flush=True)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=180.0)
    ap.add_argument("--hz", type=float, default=8.0)
    ap.add_argument("--wait", type=float, default=1800.0)
    ap.add_argument("--ep", type=int, default=3)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    pid = int(R.pid())
    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn", "pair_%s.jsonl" % tag)
    print("[pair] pid=%d FS_DIM=%d 蹲守（%.0fs / %d 局） → %s"
          % (pid, FO.FS_DIM, a.wait, a.ep, os.path.abspath(out)), flush=True)

    deadline = time.time() + a.wait
    f = open(out, "w", encoding="utf-8")
    total = 0
    try:
        for ep in range(a.ep):
            if time.time() >= deadline:
                break
            t_w = time.time()
            objs = []
            while time.time() < deadline:
                objs = FX.find_all_live(rd, sch, ticks=4, gap=0.25, quiet=True)
                if len(objs) >= 2:
                    break
                time.sleep(0.4)
            if len(objs) < 2:
                print("[pair] 等待结束，没找到 ≥2 个活对象", flush=True)
                break
            print("[pair] ★ 第 %d 局开始（等 %.0fs）活对象 %d 个：%s"
                  % (ep + 1, time.time() - t_w, len(objs),
                     ", ".join("0x%x" % o["addr"] for o in objs[:5])), flush=True)
            n = collect_pair(rd, sch, objs, a.dur, a.hz, f, ep)
            total += n
            f.flush()
            print("[pair] 第 %d 局 %d 对（累计 %d）" % (ep + 1, n, total), flush=True)
            time.sleep(4.0)
    finally:
        f.flush()
        f.close()
        rd.close()
    print("[pair] 完成，共 %d 对 → %s" % (total, os.path.abspath(out)))
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
