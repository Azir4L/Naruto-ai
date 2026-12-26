# -*- coding: utf-8 -*-
"""proto_fast.py —— 实战里快速锁定并持续采集 FighterState。

为什么要「快」
--------------
`proto_cap.py` 首轮定位扫全进程 58 段 / 2458 MB，实测 40 秒。训练教官一局
只有几十秒到两分钟，定位还没跑完就结束了（22:20~23:33 连续四局都栽在这里）。

关键观察
--------
历史上两次拿到活对象，地址都落在**同一个 17 MB 段**里：
    0x7c0d8246453c   (cap_225048, 1196 帧)
    0x7c0d820b1647   (cap_230515,   50 帧)
    → 段 0x7c0d819b8000-0x7c0d82acb000
整个 0x7c0d* 区一共 477 MB / 16 段，但真正放战斗对象的是这 17 MB。
扫 17 MB 只要 ~0.3 秒，比扫 2458 MB 快 140 倍。

用法
----
    py proto_fast.py --probe              # 只做定位，打印候选，不采
    py proto_fast.py --dur 240 --hz 8     # 定位后立刻采，边采边重锚
    py proto_fast.py --addr 0x... --dur 120   # 已知消息起点，跳过定位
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

MAXB = 256 * 1024
PAD = 64 * 1024          # 见 read_pad 的注释：小块读有 ~40 ms 固定开销


def read_pad(rd, addr, span=2400):
    """读 addr 起的 span 字节，但**按 64 KB 对齐成一次大读**。

    ★ 实测（pid 2187，同一 TCP 连接）：
          block_bin( 300 B)  →  37.8 ms  (0.0 MB/s)
          block_bin(2600 B)  →  44.3 ms  (0.1 MB/s)
          block_bin(16 KB )  →  44.1 ms  (0.4 MB/s)
          block_bin(64 KB )  →   1.6 ms  (40 MB/s)
          block_bin(256 KB)  →   4.1 ms  (61 MB/s)
      也就是说 **小于 64 KB 的读全部被 ~40 ms 固定开销吃掉**。
      之前「每帧 44 ms」根本不是解码慢，是读得太小。
      对齐到 64 KB 后同样的数据只要 1.6 ms → 采集从 8 Hz 上限变成 200+ Hz。

    返回 (bytes 片段, 片段在原始块内的偏移)。
    """
    base = (addr // PAD) * PAD
    off = addr - base
    want = off + span
    size = PAD if want <= PAD else ((want + PAD - 1) // PAD) * PAD
    try:
        buf = bytes(rd.block_bin(base, size))
    except Exception:
        return b"", 0
    return buf[off:off + span], off


def dec_fast(rd, addr, sch, span=2400):
    """用 64 KB 对齐读法解一条 FighterState。"""
    raw, _ = read_pad(rd, addr, span)
    if not raw:
        return None, 0
    try:
        d = PF.decode_fighter(raw, sch)
    except Exception:
        return None, 0
    if not isinstance(d, dict):
        return None, 0
    return d, len(d)


def dec_wide_fast(rd, addr, sch, back=1024, span=2600, scan=1400):
    """64 KB 对齐 + 多偏移试解，返回 (dict, 字段数, 消息起点)。"""
    lo = max(0, addr - back)
    raw, _ = read_pad(rd, lo, span)
    if not raw:
        return None, 0, addr
    best = (None, 0, addr)
    limit = min(scan, max(0, len(raw) - 8))
    for o in range(limit + 1):
        try:
            d = PF.decode_fighter(raw[o:], sch)
        except Exception:
            continue
        if isinstance(d, dict) and len(d) > best[1]:
            best = (d, len(d), lo + o)
    return best

# 战斗对象所在的段（历史两次命中都在这里）；定位时优先扫它，
# 扫不到再退回 0x7c0d* 全部区段，最后才全进程。
HOT_SEG = (0x7C0D819B8000, 0x7C0D82ACB000)
HOT_LO = 0x7C0D00000000
HOT_HI = 0x7C0E00000000

NESTED = ["buff_infos", "hit_infos", "be_hit_boxes", "element_infos", "cur_skill"]
SCALARS = [
    "hp", "mp", "char_id", "pos", "distance_x", "distance_z",
    "distance_from_left", "distance_from_right", "distance_from_top",
    "distance_from_bottom", "protection_level", "stun_frame", "hit_combo_num",
    "vt_level", "can_be_hit", "can_be_caught", "can_be_move", "is_liedown",
    "is_free", "hold_flag", "skill1_cd", "skill2_cd", "substitute_cd",
    "item_skill_cd", "psy_skill_left", "psy_skill_cd", "available_frame_input",
    "skill1_name", "skill2_name", "skill3_name", "skill1_skill_left",
    "skill2_skill_left", "skill3_skill_left", "item_skill_left",
    "fight_special_time_remain",
]


def hp_hits(rd, lo, hi, min_mb=0.0, limit=2000, hp_lo=50000, hp_hi=3200000):
    """在 [lo,hi) 里找「field12 tag + 3/4 字节 varint 且值在 [hp_lo,hp_hi]」。"""
    out = []
    cur = lo
    while cur < hi:
        n = min(MAXB, hi - cur)
        try:
            buf = bytes(rd.block_bin(cur, n))
        except Exception:
            cur += n
            continue
        i = buf.find(b"\x60")
        while i >= 0 and i + 5 <= len(buf):
            v = 0
            sh = 0
            j = i + 1
            ok = True
            while j < len(buf):
                c = buf[j]
                v |= (c & 0x7F) << sh
                sh += 7
                j += 1
                if not (c & 0x80):
                    break
                if sh > 28:
                    ok = False
                    break
            if ok and hp_lo <= v <= hp_hi and 1 <= j - i <= 5:
                out.append(cur + i - 1)
                if len(out) >= limit:
                    return out
            i = buf.find(b"\x60", i + 1)
        cur += n
    return out


def segs_hot(rd, strict=True):
    """返回 [(lo,hi,mb)]。

    `strict=True`（默认）只返回历史两次命中所在的 **17 MB 热段**：
    272 个 64 KB 块，两拍差分 0.55 s。战斗对象必然在这里 ——
    `cap_225048` 的 0x7c0d8246453c 和 `cap_230515` 的 0x7c0d820b1647 都落在其中。
    扫整个 0x7c0d* 区（477 MB / 7628 块）要 14 s，一局根本等不起。

    `strict=False` 时才退回整个 0x7c0d* 区，最后才全进程。
    """
    segs = PF.segs(min_mb=0.0)
    by = {(a, b): (b - a) / 1048576.0 for a, b in segs}
    if HOT_SEG in by:
        return [(HOT_SEG[0], HOT_SEG[1], by[HOT_SEG])]
    if strict:
        # 热段不在（换局后段布局可能变）：退回 0x7c0d* 里最大的几段
        hot = sorted([(a, b, mb) for (a, b), mb in by.items() if HOT_LO <= a < HOT_HI],
                     key=lambda x: -x[2])
        if hot:
            return hot[:3]
    out = []
    for (a, b), mb in by.items():
        if HOT_LO <= a < HOT_HI:
            out.append((a, b, mb))
    if not out:
        out = [(a, b, mb) for (a, b), mb in by.items() if mb >= 4.0]
    return out


def flat(d, t=None, addr=None):
    row = {}
    for k in SCALARS:
        if k in d:
            v = d[k]
            if k == "hold_flag" and isinstance(v, int) and v > 2 ** 62:
                v = -(2 ** 64 - v)
            if isinstance(v, (int, float, bool, str)):
                row[k] = v
    for k in NESTED:
        if k in d:
            v = d[k]
            row["n_" + k] = len(v) if isinstance(v, list) else 1
    if t is not None:
        row["t"] = round(t, 3)
    if addr is not None:
        row["addr"] = "0x%x" % addr
    return row


def msg_starts(buf, base, limit=4000, cid_max=2 ** 32):
    """找 FighterState 的**消息起点**，而不是 hp 字段位置。

    ★ 为什么这条比 hp 模式好得多：schema 里
          field 1 char_id  int32   → tag = 0x08
          field 2 pos      message → tag = 0x12
      所以每条 FighterState 都以 `08 <varint char_id> 12 <len>` 开头。
      直接命中起点，**不需要 dec_wide 的 1400 次偏移试解**（那一步是 9 ms/候选，
      200 个候选就是 1.8 s，这才是采集卡顿的真正来源）。

    ★ `cid_max` 不能设成小整数：实测 char_id 是**资源 ID**（如 90095025），
      不是 0~2000 的槽位号。设成 200000 会把所有真对象全过滤掉
      （23:49 那次 `块内消息起点 0 个` 就是这个）。

    `msg_starts` 返回候选起点绝对地址列表。
    """
    out = []
    i = buf.find(b"\x08")
    while i >= 0 and i + 3 <= len(buf):
        # 解 char_id varint
        v = 0
        sh = 0
        j = i + 1
        ok = True
        while j < len(buf):
            c = buf[j]
            v |= (c & 0x7F) << sh
            sh += 7
            j += 1
            if not (c & 0x80):
                break
            if sh > 35:
                ok = False
                break
        if ok and 0 < v <= cid_max and j < len(buf) and buf[j] == 0x12:
            out.append(base + i)
            if len(out) >= limit:
                return out
        i = buf.find(b"\x08", i + 1)
    return out


def block_cache_read(rd, addrs, span=300):
    """把一批地址按 64 KB 块分组，每块只读一次。返回 {addr: bytes}。

    ★ 候选中大量地址挤在同一个 64 KB 块里（热段只有 17 MB = 272 个块，
      候选 2000 个）。逐地址读 = 2000 × 1.6 ms = 3.2 s；
      按块读 = 最多 272 × 1.6 ms = 0.44 s。
    """
    groups = {}
    for a in addrs:
        groups.setdefault((a // PAD) * PAD, []).append(a)
    out = {}
    for base, lst in groups.items():
        try:
            buf = bytes(rd.block_bin(base, PAD))
        except Exception:
            continue
        for a in lst:
            o = a - base
            seg = buf[o:o + span]
            if len(seg) == span:
                out[a] = seg
    return out


def find_all_live(rd, sch, ticks=4, gap=0.25, quiet=True, min_fields=20, min_moved=2):
    """找出**所有**活着的 FighterState（不是只挑一个）。

    ★ 为什么必须多个：训练教官是 3v3，局内换人 → 一场比赛里会出现 6 个不同的
      `char_id`（实测 90211001 / 90110001 / 90024001 / 1e16d4c0 …）。
      只跟踪一个地址，采到的就是「某一个角色的一段」，无法构造成对的
      (self_state, oppo_state) 给 `fs_obs.build()` 用。
      官方 AI 的输入是 `AgentInferState{self_state, oppo_state}` 成对的。

    返回 [{'addr':..,'fields':..,'moved':set(..)}]，按变化字段数降序。
    """
    bases = []
    for a, b, mb in segs_hot(rd):
        cur = (a // PAD) * PAD
        while cur < b:
            bases.append(cur)
            cur += PAD
        if len(bases) >= 4096:
            break
    snap1 = {}
    for base in bases:
        try:
            snap1[base] = bytes(rd.block_bin(base, PAD))
        except Exception:
            pass
    time.sleep(max(0.25, gap))
    dirty = []
    for base, buf1 in snap1.items():
        try:
            buf2 = bytes(rd.block_bin(base, PAD))
        except Exception:
            continue
        if buf2 != buf1:
            dirty.append((base, buf2, sum(1 for x, y in zip(buf1, buf2) if x != y)))
    dirty.sort(key=lambda x: -x[2])

    cand = []
    for base, buf, nd in dirty[:160]:
        for a in msg_starts(buf, base, limit=400):
            cand.append(a)
        if len(cand) >= 600:
            break

    prev = {}
    moved = {a: set() for a in cand}
    best = {a: 0 for a in cand}
    for _ in range(ticks):
        for a in cand:
            d, k = dec_fast(rd, a, sch, span=2600)
            if not d:
                continue
            if k > best[a]:
                best[a] = k
            s = dict(PL.sig(d))
            p = prev.get(a)
            if p is not None:
                for key in s:
                    if key in p and p[key] != s[key]:
                        moved[a].add(str(key))
            prev[a] = s
        time.sleep(max(0.20, gap * 0.8))

    out = []
    for a in cand:
        if best[a] >= min_fields and len(moved[a]) >= min_moved:
            out.append({"addr": a, "fields": best[a], "moved": moved[a]})
    out.sort(key=lambda x: (-len(x["moved"]), -x["fields"]))
    if not quiet:
        print("[fast] 活对象 %d 个：%s"
              % (len(out), ", ".join("0x%x(%d/%d)" % (o["addr"], o["fields"], len(o["moved"]))
                                     for o in out[:6])), flush=True)
    return out


def probe(rd, sch, ticks=5, gap=0.28, quiet=False):
    """定位活对象。三级漏斗，总耗时 ~1.5 s（之前 40 s）。

    第 0 级（新增，本段的关键）：**按 64 KB 块做两拍差分**，只保留「有字节变了」
    的块。热段 17 MB = 272 个块，两拍 = 544 次大读 × 1.0 ms ≈ 0.55 s。
    这一步把「哪些块里放着每帧都在改的数据」直接找出来 —— 战斗对象必然在其中，
    而 2000 个 hp 候选只有极少数落在这些块里。

    第 1 级：在这些脏块里找 hp 模式（field12 tag + 合法 varint），候选从 2000 降到几十。
    第 2 级：轮转 N 拍，按**字段级变化**判活（防「字节在变但解出值恒定」的假活体）。
    """
    t0 = time.time()
    bases = []
    for a, b, mb in segs_hot(rd):
        cur = (a // PAD) * PAD
        while cur < b:
            bases.append(cur)
            cur += PAD
        if len(bases) >= 4096:
            break
    snap1 = {}
    for base in bases:
        try:
            snap1[base] = bytes(rd.block_bin(base, PAD))
        except Exception:
            pass
    time.sleep(max(0.25, gap))
    dirty = []
    for base, buf1 in snap1.items():
        try:
            buf2 = bytes(rd.block_bin(base, PAD))
        except Exception:
            continue
        if buf2 != buf1:
            dirty.append((base, buf2, sum(1 for x, y in zip(buf1, buf2) if x != y)))
    dirty.sort(key=lambda x: -x[2])
    if not quiet:
        print("[fast] 块差分：%d 块 / %.1fs → 脏块 %d"
              % (len(bases), time.time() - t0, len(dirty)), flush=True)

    # 只在脏块里找 **消息起点**（char_id tag + varint + pos tag），不是 hp 字段
    cand = []
    for base, buf, nd in dirty[:160]:
        for a in msg_starts(buf, base, limit=400):
            cand.append(a)
        if len(cand) >= 500:
            break

    movers = cand
    if not quiet:
        print("[fast] 脏块内消息起点候选 %d 个，字段级甄别 %d 拍…" % (len(movers), ticks), flush=True)

    # 第 2 级：轮转字段级甄别 —— **直接从消息起点解，不需要偏移扫描**
    prev = {}
    moved = {a: set() for a in movers}
    best = {a: (0, a) for a in movers}
    for _ in range(ticks):
        for a in movers:
            d, k = dec_fast(rd, a, sch, span=2600)
            if not d:
                continue
            if k > best[a][0]:
                best[a] = (k, a)
            s = dict(PL.sig(d))
            p = prev.get(a)
            if p is not None:
                for key in s:
                    if key in p and p[key] != s[key]:
                        moved[a].add(str(key))
            prev[a] = s
        time.sleep(max(0.20, gap * 0.8))

    ranked = sorted(((a, best[a][1], moved[a], best[a][0]) for a in movers),
                    key=lambda x: (-len(x[2]), -x[3]))
    if not quiet:
        for a, msg, mv, k in ranked[:8]:
            print("   0x%-14x %2d 字段 变 %2d %s"
                  % (a, k, len(mv), ",".join(sorted(mv)[:6])[:56]), flush=True)
    live = [x for x in ranked if len(x[2]) >= 2]
    if not live:
        return None, set()
    a, msg, mv, k = live[0]
    return msg, mv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--addr", default=None)
    ap.add_argument("--dur", type=float, default=0.0)
    ap.add_argument("--hz", type=float, default=8.0)
    ap.add_argument("--ticks", type=int, default=5)
    ap.add_argument("--gap", type=float, default=0.28)
    ap.add_argument("--refind", type=float, default=6.0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    pid = int(R.pid())
    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn", "fast_%s.jsonl" % tag)
    print("[fast] pid=%d → %s" % (pid, os.path.abspath(out)), flush=True)

    addr = int(a.addr, 16) if a.addr else None
    if addr is None:
        msg, mv = probe(rd, sch, a.ticks, a.gap)
        if not msg:
            print("[fast] 没找到活对象（战斗还没开始？）")
            rd.close()
            return 1
        addr = msg
        print("[fast] ★ 消息起点 0x%x  变化 %s" % (addr, ",".join(sorted(mv))[:70]), flush=True)

    if a.probe or a.dur <= 0:
        rd.close()
        return 0

    dt = 1.0 / max(1.0, a.hz)
    t0 = time.time()
    nxt = t0 + a.refind
    n = 0
    miss = 0
    f = open(out, "w", encoding="utf-8")
    try:
        while time.time() - t0 < a.dur:
            ts = time.time()
            d, k = dec_fast(rd, addr, sch, span=2600)
            if d and k >= 20:
                miss = 0
                f.write(json.dumps(flat(d, ts - t0, addr), ensure_ascii=False) + "\n")
                n += 1
                if n % 40 == 0:
                    f.flush()
            else:
                miss += 1
            if miss >= 3 or time.time() >= nxt:
                nxt = time.time() + a.refind
                miss = 0
                try:
                    d2, k2, nmsg = dec_wide_fast(rd, addr, sch, back=0x1000, span=0x6000, scan=0x2000)
                    if d2 and k2 >= 20 and nmsg != addr:
                        print("[fast] 平移 0x%x → 0x%x(%d)" % (addr, nmsg, k2), flush=True)
                        addr = nmsg
                    elif k2 < 20:
                        msg, mv = probe(rd, sch, ticks=3, gap=0.25, quiet=True)
                        if msg:
                            print("[fast] 重定位 0x%x → 0x%x" % (addr, msg), flush=True)
                            addr = msg
                except Exception as e:
                    print("[fast] 重定位异常 %r" % (e,), flush=True)
            sl = dt - (time.time() - ts)
            if sl > 0:
                time.sleep(sl)
    finally:
        f.flush()
        f.close()
        rd.close()
    print("[fast] 采到 %d 拍 → %s" % (n, os.path.abspath(out)))
    return 0 if n else 1


if __name__ == "__main__":
    raise SystemExit(main())
