# -*- coding: utf-8 -*-
"""proto_pair2.py —— 成对采集（用**动作探针**确定谁是「我方」）。

为什么重写
----------
上一版 `proto_pair.py` 用「`distance_from_left` 滑动方差大的是我方」判边。
实测 `pair_001528.jsonl` 511 帧里 **83% 两边 `char_id` 相同**：

    (90240001, 90240001) 277 帧     ← 两个**敌人**被配成一对
    (90106001, 90106001) 144 帧     ← 同上
    (90024001, 90464001)  30 帧     ← 这才是真配对的少数

原因：3v3 场上同时有 4~6 个活的 `FighterState`，敌人也在跑动，方差判据
分不出敌我，只会挑「动得最厉害的两个」。这样的数据 `hp_diff` / `dist` /
`rel_cos` 全是错的，喂进训练比没数据更糟。

这一版改成**两次动作探针**（代价约 2 秒，只在开打时做一次）：

1. **我方**：发 `act1 2`（+x）两拍、再 `act1 6`（−x）两拍，
   `distance_from_left` 变化最大的那个 `FighterState` 就是我方。
2. **敌方**：发 `act1 10`（skill1，冲刺型，射程 4.82），
   血量掉的那个就是敌方（排除我方）。

两次探针都是**因果判据**：不是我猜它动，是我让它动/让它掉血。

之后每拍按 `(char_id, hp 连续性, u 连续性)` 跟踪这两个对象，
地址平移时用 `dec_wide_fast` 就地重找，丢目标才回退到全量 `find_all_live`。

用法
----
    py proto_pair2.py --dur 240 --wait 1800 --hz 8 --ep 3
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import nrtread as NR
import relaunch as R
import nrtnet

import proto_find as PF
import proto_fast as FX
import fs_obs as FO


# ---------------------------------------------------------------- 动作探针

def _send(act, idx, hold=0.0):
    """发一个动作。act 为 None 时静默跳过（离线自测用）。"""
    if act is None:
        return
    try:
        act.send("act1 %d" % int(idx))
    except Exception as e:                       # 注入通道偶发 OSError
        print("[pair2]   act1 %d 失败 %s" % (idx, e), flush=True)
    if hold > 0:
        time.sleep(hold)


def _read_L(rd, sch, objs):
    """读一批对象当前的 distance_from_left。返回 {addr: L}（解不出的跳过）。

    ★ `dec_wide_fast` 返回 **3 个值** `(dict, 字段数, 消息起点)`，
      和 `dec_fast` 的 2 个值不一样 —— 这里统一成只取 dict。
    """
    out = {}
    for o in objs:
        d, k = FX.dec_fast(rd, o["addr"], sch, span=2600)
        if not d:
            d, k, _ = FX.dec_wide_fast(rd, o["addr"], sch)
        L = FO._f(d.get("distance_from_left"), None) if d else None
        if L is not None:
            out[o["addr"]] = L
    return out


def probe_self(rd, sch, objs, act, quiet=False):
    """发方向键，`distance_from_left` 变化最大的就是我方。

    返回 (addr, char_id) 或 (None, None)。
    """
    if len(objs) < 1:
        return None, None
    L0 = _read_L(rd, sch, objs)
    if not L0:
        return None, None

    _send(act, 2, 0.12)           # D → +x
    _send(act, 2, 0.12)
    time.sleep(0.35)
    L1 = _read_L(rd, sch, objs)
    _send(act, 6, 0.12)           # A → −x 回中，别把自己顶到墙上
    _send(act, 6, 0.12)
    time.sleep(0.25)

    if not L1:
        return None, None
    delta = {}
    for a, v in L1.items():
        if a in L0:
            delta[a] = abs(v - L0[a])
    if not delta:
        return None, None
    ranked = sorted(delta.items(), key=lambda kv: -kv[1])
    best, bd = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if bd < 0.05:
        if not quiet:
            print("[pair2]   方向探针无效：最大 |ΔL|=%.3f（可能被硬直/贴墙挡住）" % bd,
                  flush=True)
        return None, None
    # 判据必须拉开差距，否则可能是「两个都在动」
    if second > 0 and bd < second * 1.6:
        if not quiet:
            print("[pair2]   方向探针不明确：最好 %.3f vs 次好 %.3f" % (bd, second),
                  flush=True)
    d, k = FX.dec_fast(rd, best, sch, span=2600)
    cid = d.get("char_id") if d else None
    if not quiet:
        print("[pair2]   ★ 我方 = 0x%x  |ΔL|=%.3f  char_id=%s  (%d 字段)"
              % (best, bd, cid, k), flush=True)
    return best, cid


def probe_opp(rd, sch, objs, act, self_addr, tries=2, quiet=False):
    """发技能，掉血的那个（排除我方）就是敌方。

    返回 (addr, char_id) 或 (None, None)。
    """
    others = [o for o in objs if o["addr"] != self_addr]
    if not others:
        return None, None
    for t in range(tries):
        hp0 = {}
        for o in others:
            d, _ = FX.dec_fast(rd, o["addr"], sch, span=2600)
            if not d:
                d, _, _ = FX.dec_wide_fast(rd, o["addr"], sch)
            if d and d.get("hp") is not None:
                hp0[o["addr"]] = FO._f(d.get("hp"))
        if not hp0:
            return None, None
        _send(act, 10)            # skill1，冲刺型，射程 4.82
        time.sleep(1.30)          # 「下发→扣血」固定 500 ms，留够两段伤害
        best, bdrop = None, 0.0
        for a in hp0:
            d, _ = FX.dec_fast(rd, a, sch, span=2600)
            if not d:
                d, _, _ = FX.dec_wide_fast(rd, a, sch)
            if not d or d.get("hp") is None:
                continue
            drop = hp0[a] - FO._f(d.get("hp"))
            if drop > bdrop:
                best, bdrop = a, drop
        if best is not None and bdrop > 1000:
            d, k = FX.dec_fast(rd, best, sch, span=2600)
            cid = d.get("char_id") if d else None
            if not quiet:
                print("[pair2]   ★ 敌方 = 0x%x  掉血 %.0f  char_id=%s  (%d 字段)"
                      % (best, bdrop, cid, k), flush=True)
            return best, cid
        if not quiet:
            print("[pair2]   技能探针第 %d 次没打中（最大掉血 %.0f），重试"
                  % (t + 1, bdrop), flush=True)
        time.sleep(0.5)
    return None, None


# ---------------------------------------------------------------- 跟踪

class Track(object):
    """跟踪一个对象：地址会平移，按 (char_id, hp, u) 认亲。"""

    def __init__(self, addr, d):
        self.addr = addr
        self.cid = d.get("char_id") if d else None
        self.hp = FO._f(d.get("hp"), None) if d else None
        self.L = FO._f(d.get("distance_from_left"), None) if d else None
        self.miss = 0

    def ok(self, d):
        if not d:
            return False
        cid = d.get("char_id")
        # char_id 有时解不出（同一 field 多次出现给 list），那时不拿它否决
        if self.cid is not None and cid is not None and cid != self.cid:
            return False
        return d.get("hp") is not None

    def adopt(self, addr, d):
        self.addr = addr
        self.hp = FO._f(d.get("hp"), None)
        self.L = FO._f(d.get("distance_from_left"), None)
        self.miss = 0


def read_one(rd, sch, tr):
    """读一个被跟踪的对象。先 dec_fast，失败再 dec_wide_fast（重锚）。"""
    d, k = FX.dec_fast(rd, tr.addr, sch, span=2600)
    if tr.ok(d):
        tr.adopt(tr.addr, d)
        return d
    d2, k2, start = FX.dec_wide_fast(rd, tr.addr, sch, back=0x1000, span=0x6000,
                                     scan=0x2000)
    if tr.ok(d2):
        # ★ 重锚的关键：把跟踪地址换成新的消息起点，否则下一拍又解不出
        tr.adopt(start, d2)
        if not getattr(tr, "_moved", False):
            tr._moved = True
        return d2
    tr.miss += 1
    return None


# ---------------------------------------------------------------- 采集

def collect(rd, sch, me, op, dur, hz, f, ep, quiet=False):
    """按拍采集成对数据。me / op 是 Track。返回采到的对数。"""
    dt = 1.0 / max(1.0, hz)
    t0 = time.time()
    n = 0
    relost = 0
    while time.time() - t0 < dur:
        ts = time.time()
        ds = read_one(rd, sch, me)
        do = read_one(rd, sch, op)
        if ds is None or do is None:
            relost += 1
            # 连续丢目标才重扫（重扫 2 秒，不能每拍都做）
            if relost >= 3:
                objs = FX.find_all_live(rd, sch, ticks=3, gap=0.20, quiet=True)
                if objs:
                    cand = []
                    for o in objs:
                        d, _ = FX.dec_fast(rd, o["addr"], sch, span=2600)
                        if me.ok(d):
                            cand.append((abs(FO._f(d.get("distance_from_left"), 0.0)
                                             - (me.L or 0.0)), "me", o["addr"], d))
                        if op.ok(d):
                            cand.append((abs(FO._f(d.get("distance_from_left"), 0.0)
                                             - (op.L or 0.0)), "op", o["addr"], d))
                    for _, who, a, d in sorted(cand, key=lambda x: x[0])[:2]:
                        (me if who == "me" else op).adopt(a, d)
                relost = 0
            sl = dt - (time.time() - ts)
            if sl > 0:
                time.sleep(sl)
            continue
        relost = 0

        vec, info = FO.build(ds, do)
        ok, why = FO.check(vec)
        if ok:
            rec = {
                "t": round(ts - t0, 3), "ep": ep,
                "self_addr": "0x%x" % me.addr, "opp_addr": "0x%x" % op.addr,
                "self_id": ds.get("char_id"), "opp_id": do.get("char_id"),
                "dist": round(info.get("dist_raw", 0.0), 4),
                "obs": [round(float(v), 5) for v in vec],
            }
            # 原始字段全留（将来补维度不用重采）
            for side, d in (("s", ds), ("o", do)):
                for k2 in FX.SCALARS:
                    if k2 in d:
                        rec["%s_%s" % (side, k2)] = d[k2]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
            if n % 20 == 0:
                f.flush()
        sl = dt - (time.time() - ts)
        if sl > 0:
            time.sleep(sl)
    if not quiet:
        print("[pair2]   本局 %d 对" % n, flush=True)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=240.0)
    ap.add_argument("--hz", type=float, default=8.0)
    ap.add_argument("--wait", type=float, default=1800.0)
    ap.add_argument("--ep", type=int, default=3)
    ap.add_argument("--out", default="")
    ap.add_argument("--no-act", action="store_true", help="不发探针（只读，离线自测）")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    pid = int(R.pid())
    act = None if a.no_act else nrtnet.ActClient()
    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn",
                                "pair2_%s.jsonl" % tag)
    print("[pair2] pid=%d FS_DIM=%d 蹲守（%.0fs / %d 局） → %s"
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
                print("[pair2] 等待结束，没找到 ≥2 个活对象", flush=True)
                break
            print("[pair2] ★ 第 %d 局开始（等 %.0fs）活对象 %d 个"
                  % (ep + 1, time.time() - t_w, len(objs)), flush=True)

            # ---- 两次探针确定敌我
            sa, _ = probe_self(rd, sch, objs, act)
            if sa is None:
                print("[pair2] 方向探针拿不到我方，跳过本局", flush=True)
                continue
            d, _ = FX.dec_fast(rd, sa, sch, span=2600)
            me = Track(sa, d)
            oa, _ = probe_opp(rd, sch, objs, act, sa)
            if oa is None:
                print("[pair2] 技能探针拿不到敌方，跳过本局", flush=True)
                continue
            d, _ = FX.dec_fast(rd, oa, sch, span=2600)
            op = Track(oa, d)

            n = collect(rd, sch, me, op, a.dur, a.hz, f, ep)
            total += n
            f.flush()
            print("[pair2] 第 %d 局 %d 对（累计 %d）" % (ep + 1, n, total), flush=True)
            time.sleep(4.0)
    finally:
        f.flush()
        f.close()
        rd.close()
        if act is not None:
            try:
                act.close()
            except Exception:
                pass
    print("[pair2] 完成，共 %d 对 → %s" % (total, os.path.abspath(out)))
    return 0 if total else 1


if __name__ == "__main__":
    sys.exit(main())
