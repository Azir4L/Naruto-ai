# -*- coding: utf-8 -*-
"""proto_pair3.py —— 成对采集（用 **char_id 白名单** 判边，最可靠的判据）。

为什么有第三版
--------------
- `proto_pair.py` 用「`distance_from_left` 方差大的是我方」→ 实测 511 帧里
  **83% 两边 `char_id` 相同**，配出来的是「敌人 vs 敌人」。
- `proto_pair2.py` 改用「发方向键 / 发技能」的动作探针，逻辑上对，但要额外
  2 秒且会被硬直、贴墙、CD 打乱。

真正的判据藏在 `char_id` 里：它是**资源 ID = 忍者基础 ID × 1000 + 变体号**。

    90464001 // 1000 = 90464  → 宇智波佐助[侠隐江湖]   ★我方
    90110001 // 1000 = 90110  → 宇智波带土[暴怒]       ★我方
    90114001 // 1000 = 90114  → 宇智波带土[忍界大战]   ★我方
    90211001 // 1000 = 90211  → 训练教官侧忍者（敌人）
    90024001 // 1000 = 90024  → 训练教官侧忍者（敌人）

`models/lineup.json` 里已经有我方三人的 ID。所以：**`char_id // 1000`
落在阵容白名单里 = 我方，其余 = 敌方**。这条判据不依赖运动、不依赖探针、
每帧都能用，而且敌方可以同时有多个（3v3 换人），按「距离我方最近」取主目标。

用法
----
    py proto_pair3.py --dur 240 --wait 1800 --hz 8 --ep 3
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
import proto_fast as FX
import fs_obs as FO


# 我方阵容（models/lineup.json）。任何人不在这个白名单里的都是敌人。
MY_IDS = {90464: "侠隐佐助", 90114: "忍战带土", 90110: "暴怒带土"}
MY_BASE = set(MY_IDS)


def base_of(cid):
    """char_id → 忍者基础 ID（资源 ID = base*1000 + 变体号）。"""
    if isinstance(cid, (list, tuple)):
        for x in cid:
            r = base_of(x)
            if r is not None:
                return r
        return None
    if not isinstance(cid, int):
        return None
    b = cid // 1000
    return b if b > 0 else None


def is_mine(cid):
    b = base_of(cid)
    return b in MY_BASE if b is not None else False


def name_of(cid):
    b = base_of(cid)
    return MY_IDS.get(b, "敌%d" % (b or 0))


# ---------------------------------------------------------------- 严格判活
# ★ 2026-11-07 01:00 实测教训：`find_all_live` 判「4 拍里有 2 个字段变了」，
#   但**错位解码**时变的是消息边界之外的垃圾字节（同一 field 被读成
#   `distance_from_left = [13.9, '343033ba...(hex)', '14040\x00\x00\x00']`
#   这种 list 拼接），真正的 hp / 坐标一帧都没动。于是配对正确、格式合格、
#   28 帧里 39 维**全部常量** —— 数据废掉，而且不报错。
#   所以「活」的判据必须是**语义字段变了**，且字段本身必须是标量。
LIVE_KEYS = ("hp", "distance_from_left", "distance_from_bottom",
             "skill1_cd", "skill2_cd", "substitute_cd",
             "available_frame_input", "cur_skill")


def _scalar(v):
    """只接受标量。list 说明解码错位（多个 field 被读成同一个）。"""
    if isinstance(v, (list, tuple)):
        return None
    return FO._f(v, None)


def good(d):
    """合格的一帧：hp 与坐标都必须是标量，且 char_id 能解出基础 ID。"""
    if not d:
        return False
    if _scalar(d.get("hp")) is None:
        return False
    if _scalar(d.get("distance_from_left")) is None:
        return False
    if base_of(d.get("char_id")) is None:
        return False
    return True


def _sig_live(d):
    return tuple(_scalar(d.get(k)) for k in LIVE_KEYS)


def _read_seg(rd, a, b):
    """整段读回来（按 256 KB 分块，实测热段 17 MB 只要 0.28 s / 60 MB/s）。

    ★ 别再用「每 64 KB 一个 block_bin」拼全段：274 块 × 1.6 ms 的**往返次数**
      才是瓶颈（实测 3.11 s）。分成 69 个 256 KB 请求只要 0.28 s。
    """
    parts = []
    cur = a
    while cur < b:
        n = min(FX.MAXB, b - cur)
        try:
            parts.append(bytes(rd.block_bin(cur, n)))
        except Exception:
            parts.append(b"\x00" * n)
        cur += n
    return b"".join(parts)


def _dec_at(buf, base, addr, sch, span=2600):
    """从**已经读回来的整段缓冲**里解析一条 FighterState，零额外 IO。"""
    off = addr - base
    if off < 0 or off + 8 > len(buf):
        return None, 0
    raw = buf[off:off + span]
    try:
        d = PF.decode_fighter(raw, sch)
    except Exception:
        return None, 0
    if not isinstance(d, dict):
        return None, 0
    return d, len(d)


def gather_live(rd, sch, gap=0.16, quiet=True, wide=False, max_cand=600):
    """扫一遍并**同时验证活性**。

    ★ 2026-11-07 二次重写（关键）：候选地址全部落在**刚读回来的整段缓冲**里，
      所以两拍判活不需要再逐地址 `dec_fast`（328 次 64 KB 往返 ≈ 0.5 s + 排队）。
      现在只做 2 次整段读（17 MB × 2 ≈ 0.56 s），剩下全是内存里的解析。
      实测从 3.11 s → 目标 < 0.9 s。

    三层判活，缺一不可：
      1. 段字节必须变过（排除静态副本）；
      2. `msg_starts` 命中真正的消息起点（不是 hp 字段位置 —— 错位解码会静默产出垃圾）；
      3. 两拍 `LIVE_KEYS` 语义字段至少变一项（排除「字节因 GC 标记而变」的死对象）。
    """
    tiers = [FX.segs_hot(rd, strict=True)]
    if wide:
        # ★ 不能直接再调一次 segs_hot(strict=False)：HOT_SEG 存在时它也会返回同一段，
        #   等于把 17 MB 白读两遍（实测 1.98 s vs 1.00 s）。这里显式排掉热段。
        allsegs = FX.segs_hot(rd, strict=False)
        rest = [s for s in allsegs if not (s[0] <= FX.HOT_SEG[0] and s[1] >= FX.HOT_SEG[1])]
        if rest:
            tiers.append(rest)

    for ti, segs in enumerate(tiers):
        snap = []
        total_mb = 0.0
        for a, b, mb in segs:
            total_mb += mb
            snap.append((a, b, _read_seg(rd, a, b)))
            if total_mb > 200:
                break
        if not snap:
            continue
        time.sleep(max(0.12, gap))

        seg2 = []
        cand = []
        for a, b, buf in snap:
            buf2 = _read_seg(rd, a, b)
            seg2.append((a, b, buf2))
            if buf2 == buf:
                continue                      # 整段没变 → 跳过，省下解候选的时间
            # ★ 候选必须从**两拍各自**的缓冲里都找：消息起点每帧会平移几个字节，
            #   只用第二拍的起点去解第一拍的缓冲会错位（历史上「字段数对但值是垃圾」）。
            cand.extend(FX.msg_starts(buf, a, limit=max_cand))
            cand.extend(FX.msg_starts(buf2, a, limit=max_cand))
            if len(cand) >= max_cand:
                break
        cand = list(dict.fromkeys(cand))
        if not cand:
            if not quiet:
                print("[pair3]   第 %d 层：%.0f MB 无脏段" % (ti, total_mb), flush=True)
            continue

        # ★★ 判活不能用「同一地址在两拍都能解出且值不同」。
        #    2026-11-07 01:24 实测：热段 166 个候选、19 个 good，但「活 0」。
        #    根因是**活对象的消息起点每帧平移几个字节**（FS_CAPTURE.md 记录过
        #    `0x...d608 → 0x...d73c`），用第一拍的地址去解第二拍必然错位 →
        #    good(d1)=False → 活对象被跳过；而静态副本地址不动、能解但永不变化。
        #    两个条件叠加就得到恒 0。
        #    正确判据：把两拍各自解码出的**签名集合**相比，
        #    第二拍里出现的「第一拍没有的签名」就是刚被写过的记录。
        # 逐段取消息起点并就地解码（零额外 IO）
        f1 = []
        for a, _b, buf in snap:
            for s in FX.msg_starts(buf, a, limit=max_cand):
                d, _k = _dec_at(buf, a, s, sch)
                if good(d):
                    f1.append((s, d, a))
        f2 = []
        for a, _b, buf in seg2:
            for s in FX.msg_starts(buf, a, limit=max_cand):
                d, _k = _dec_at(buf, a, s, sch)
                if good(d):
                    f2.append((s, d, a))

        seen1 = {_sig_live(d) for _s, d, _a in f1}
        fresh = [(s, d, a) for s, d, a in f2 if _sig_live(d) not in seen1]
        # 同一 char_id 可能有多条新签名（换局过渡），取字段最多的那条
        best = {}
        for s, d, a in fresh:
            cid = d.get("char_id")
            if cid not in best or len(d) > len(best[cid][1]):
                best[cid] = (s, d, a)
        out = [(s, d, base_of(d.get("char_id"))) for s, d, a in best.values()]
        first = len(f1)
        if not quiet:
            print("[pair3]   第 %d 层：%.0f MB / 候选 %d / 合格 %d / 活 %d"
                  % (ti, total_mb, len(cand), first, len(out)), flush=True)
        if out or ti == len(tiers) - 1:
            return out
    return []


def gather(rd, sch, quiet=True):
    """兼容旧调用：先走严格版，抓不到再退回宽松版。"""
    out = gather_live(rd, sch, quiet=quiet, wide=True)
    if out:
        return out
    objs = FX.find_all_live(rd, sch, ticks=4, gap=0.22, quiet=quiet)
    out = []
    for o in objs:
        d, k = FX.dec_fast(rd, o["addr"], sch, span=2600)
        if not d:
            d, k, _ = FX.dec_wide_fast(rd, o["addr"], sch)
        if not good(d):
            continue
        out.append((o["addr"], d, base_of(d.get("char_id"))))
    return out


def pick(rows, quiet=False):
    """从候选里挑 (self, opp)。返回 (me_triple, op_triple) 或 (None, None)。"""
    mine = [r for r in rows if r[2] in MY_BASE]
    other = [r for r in rows if r[2] is not None and r[2] not in MY_BASE]
    if not mine:
        if not quiet:
            print("[pair3]   没找到我方对象（阵容 ID 一个都没出现）", flush=True)
        return None, None
    # 我方：如果我方有多个（换人过渡期），取 hp 最大的那个（新上场的满血）
    mine.sort(key=lambda r: -FO._f(r[1].get("hp")))
    me = mine[0]
    if not other:
        if not quiet:
            print("[pair3]   没找到敌方对象", flush=True)
        return None, None

    def uv(r):
        u, v, _, _, ok = FO._uv_of(r[1])
        return (u, v) if ok else (None, None)

    um, vm = uv(me)
    if um is None:
        return None, None
    best, bd = None, 1e9
    for r in other:
        uo, vo = uv(r)
        if uo is None:
            continue
        d = ((uo - um) ** 2 + (vo - vm) ** 2) ** 0.5
        if d < bd:
            best, bd = r, d
    if best is None:
        return None, None
    if not quiet:
        print("[pair3]   ★ 我方=%s(0x%x) 敌方=%s(0x%x) 相距 %.2f"
              % (name_of(me[1].get("char_id")), me[0],
                 name_of(best[1].get("char_id")), best[0], bd), flush=True)
    return me, best


class Track(object):
    """跟踪一个对象；地址会平移，按 char_id + hp 连续性认亲。"""

    def __init__(self, addr, d, base):
        self.addr = addr
        self.base = base
        self.hp = FO._f(d.get("hp"), None)
        self.L = FO._f(d.get("distance_from_left"), None)
        self.miss = 0
        self.moves = 0
        # ★ 冻结检测：存活判据只能是「语义字段变」，不是「解得出字段」。
        #   历史事故：跟踪了一个静态副本，28 帧 39 维全常量却全部通过格式检查。
        self.sig = _sig_live(d)
        self.frozen = 0

    def ok(self, d):
        if not good(d):
            return False
        b = base_of(d.get("char_id"))
        if self.base is not None and b is not None and b != self.base:
            return False
        return True

    def adopt(self, addr, d):
        if addr != self.addr:
            self.moves += 1
        self.addr = addr
        self.hp = FO._f(d.get("hp"), None)
        self.L = FO._f(d.get("distance_from_left"), None)
        s = _sig_live(d)
        if s == self.sig:
            self.frozen += 1
        else:
            self.frozen = 0
            self.sig = s
        self.miss = 0

    def dead(self, n=6):
        """连续 n 拍语义字段没变 → 认为跟到了死副本，要求重新定位。"""
        return self.frozen >= n


def read_track(rd, sch, tr):
    """读一个被跟踪的对象。失败时用 dec_wide_fast 就地重锚（±32 KB）。"""
    d, k = FX.dec_fast(rd, tr.addr, sch, span=2600)
    if tr.ok(d):
        tr.adopt(tr.addr, d)
        return d
    d2, k2, start = FX.dec_wide_fast(rd, tr.addr, sch, back=0x4000,
                                     span=0x10000, scan=0x8000)
    if tr.ok(d2):
        tr.adopt(start, d2)
        return d2
    tr.miss += 1
    return None


def collect(rd, sch, me, op, dur, hz, f, ep, quiet=False):
    dt = 1.0 / max(1.0, hz)
    t0 = time.time()
    n = 0
    relost = 0
    skipped = 0
    while time.time() - t0 < dur:
        ts = time.time()
        ds = read_track(rd, sch, me)
        do = read_track(rd, sch, op)
        # ★ 冻结也是「跟丢了」：历史事故里跟踪对象 28 帧全常量却一路通过。
        if (ds is not None and me.dead()) or (do is not None and op.dead()):
            ds = do = None
        if ds is None or do is None:
            relost += 1
            if relost >= 2:
                rows = gather_live(rd, sch, quiet=True, wide=True)
                m, o = pick(rows, quiet=True)
                if m and o:
                    me = Track(m[0], m[1], m[2])
                    op = Track(o[0], o[1], o[2])
                    if not quiet:
                        print("[pair3]   重定位 → 我方 0x%x（%s）敌方 0x%x（%s）"
                              % (me.addr, name_of(m[1].get("char_id")),
                                 op.addr, name_of(o[1].get("char_id"))), flush=True)
                else:
                    skipped += 1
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
                "self_base": me.base, "opp_base": op.base,
                "dist": round(info.get("dist_raw", 0.0), 4),
                "obs": [round(float(v), 5) for v in vec],
            }
            for side, d in (("s", ds), ("o", do)):
                for k2 in FX.SCALARS:
                    if k2 in d:
                        rec["%s_%s" % (side, k2)] = d[k2]
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
            if n % 10 == 0:
                f.flush()
        sl = dt - (time.time() - ts)
        if sl > 0:
            time.sleep(sl)
    if not quiet:
        print("[pair3]   本局 %d 对（我方平移 %d / 敌方平移 %d / 重新配对失败 %d）"
              % (n, me.moves, op.moves, skipped), flush=True)
    return n, me, op


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=240.0)
    ap.add_argument("--hz", type=float, default=8.0)
    ap.add_argument("--wait", type=float, default=1800.0)
    ap.add_argument("--ep", type=int, default=3)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    pid = int(R.pid())
    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn",
                                "pair3_%s.jsonl" % tag)
    print("[pair3] pid=%d FS_DIM=%d 阵容白名单 %s"
          % (pid, FO.FS_DIM, sorted(MY_BASE)), flush=True)
    print("[pair3] 蹲守 %.0fs / 最多 %d 局 → %s"
          % (a.wait, a.ep, os.path.abspath(out)), flush=True)

    deadline = time.time() + a.wait
    f = open(out, "w", encoding="utf-8")
    total = 0
    try:
        for ep in range(a.ep):
            if time.time() >= deadline:
                break
            t_w = time.time()
            me = op = None
            while time.time() < deadline:
                rows = gather(rd, sch, quiet=True)
                me, op = pick(rows, quiet=True)
                if me and op:
                    break
                time.sleep(0.5)
            if not (me and op):
                print("[pair3] 等待结束，没配上对", flush=True)
                break
            print("[pair3] ★ 第 %d 局开始（等 %.0fs）我方=%s 敌方=%s"
                  % (ep + 1, time.time() - t_w,
                     name_of(me[1].get("char_id")),
                     name_of(op[1].get("char_id"))), flush=True)
            T1 = Track(me[0], me[1], me[2])
            T2 = Track(op[0], op[1], op[2])
            n, T1, T2 = collect(rd, sch, T1, T2, a.dur, a.hz, f, ep)
            total += n
            f.flush()
            print("[pair3] 第 %d 局 %d 对（累计 %d）" % (ep + 1, n, total), flush=True)
            time.sleep(2.0)
    finally:
        f.flush()
        f.close()
        rd.close()
    print("[pair3] 完成，共 %d 对 → %s" % (total, os.path.abspath(out)))
    return 0 if total else 1


if __name__ == "__main__":
    sys.exit(main())
