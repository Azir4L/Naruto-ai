# -*- coding: utf-8 -*-
"""proto_cap.py —— 实战里**持续采集**活的 FighterState 全字段（官方 51 字段真值）。

2026-11-06 22:0x 首次拿到活对象的证据
------------------------------------
`proto_hunt.py` 在实战里命中 300 个候选，其中
    0x7c0c4d6e2061  20 拍内变化字段：
        skill1_cd / skill1_special_time_remain / skill2_cd /
        skill3_special_time_remain / substitute_cd / element_infos / ...
    0x7c0c4d6e21e2  20 拍内变化字段：
        available_frame_input / be_hit_boxes / buff_infos / can_be_* / ...
这是本项目第一次拿到**逐帧在变**的官方状态对象（此前训练场那 7 条全是冻结残留）。

解出来的字段（21 个标量 + 3 个嵌套）：
    can_be_caught / can_be_hit / can_be_move / cur_skill / fight_special_time_remain
    hold_flag / item_skill_left / mp / protection_level
    skill1_cd / skill1_name / skill1_special_time_remain
    skill2_cd / skill2_name / skill2_special_time_remain
    skill3_name / skill3_special_time_remain / substitute_cd
    嵌套：buff_infos / hit_infos / be_hit_boxes

用法
----
    py proto_cap.py --dur 120 --hz 10 --out ../models/nn/cap_$(tag).jsonl
    py proto_cap.py --dur 120 --addr 0x7c0c4d6e2061     # 已知地址直接盯

设计要点
--------
1. **自动重定位**：战斗里对象会新建/移动，每 `--refind` 秒重扫一次，
   把新命中里「和上次签名最像」的那个当成同一对象。
2. **一局一文件**：结算页出现（focus 变化或 hp 归零）就收尾。
3. **每拍一行**：`t / addr / 全部标量 / 嵌套消息的字段数`，直接能进训练。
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
import proto_find as PF
import proto_live2 as PL
import relaunch as R

# 官方 FighterState 里我们最关心的标量字段（其余照抄到 jsonl）
SCALARS = [
    "char_id", "hp", "mp", "dir", "distance_x", "distance_z",
    "distance_from_left", "distance_from_right", "distance_from_top", "distance_from_bottom",
    "can_be_hit", "can_be_caught", "can_be_move", "is_free", "is_liedown",
    "stun_frame", "skill1_cd", "skill2_cd", "substitute_cd",
    "item_skill_cd", "item_skill_left", "psy_skill_left", "psy_skill_cd",
    "protection_level", "hit_combo_num", "vt_level",
    "skill1_name", "skill2_name", "skill3_name", "skillC_name", "skillD_name",
    "skill1_skill_left", "skill2_skill_left", "skill3_skill_left",
    "available_frame_input", "hold_flag", "hit_msg_id",
]
NESTED = ["buff_infos", "hit_infos", "be_hit_boxes", "element_infos", "cur_skill"]


def flat(d):
    """把 decode_fighter 的结果压成一行可直接 json 的记录。"""
    row = {}
    for k in SCALARS:
        if k in d:
            v = d[k]
            if isinstance(v, (int, float, bool, str)):
                # hold_flag 是 uint64 -1，json 里保持可读
                if isinstance(v, int) and v > 2 ** 63:
                    v = v - 2 ** 64
                row[k] = v
    for k in NESTED:
        v = d.get(k)
        if isinstance(v, list):
            row["n_" + k] = len(v)
        elif isinstance(v, dict):
            row["n_" + k] = 1
            for kk, vv in v.items():
                if isinstance(vv, (int, float, bool, str)):
                    row[k + "_" + str(kk)] = vv
    return row


def reanchor(rd, addr, sch, win=0x10000, step=0x2000):
    """在 addr ±win 内重找 hp varint，返回「解出字段最多」的那个新地址。

    为什么需要它：实战里那份 FighterState 是**每帧重新序列化的临时缓冲**，
    战斗一开始地址就可能整体平移（22:16 那局实测 `0x7c0c438ba698` 开局解出
    22 个字段、20 秒后同一地址只剩 0 个字段、head 变成 `3f60e0cf...`）。
    整进程重扫一次要 30 秒，等不起；但对象一般不会跑远，±64 KB 够。
    """
    pat = [p[1] if isinstance(p, tuple) else p for p in PF.patterns([PF.HP_FULL])]
    best = (0, None)
    lo = max(0, addr - win)
    cur = lo
    hi = addr + win
    while cur < hi:
        n = min(step, hi - cur)
        try:
            buf = bytes(rd.block_bin(cur, n))
        except Exception:
            cur += n
            continue
        for p in pat:
            i = buf.find(p)
            while i >= 0:
                cand = cur + i - 1
                d, k, _ = PL.dec(rd, cand, sch)
                if k > best[0]:
                    best = (k, cand)
                i = buf.find(p, i + 1)
        cur += n
    return best[1], best[0]


def quick_alive(rd, hits, sch, gap=0.35, keep=24):
    """两拍 raw 差分挑活对象 —— **不解码**，纯字节比较。

    为什么不能沿用 `proto_live2.watch()`：它对每个候选连读 3~8 秒。
    300 个候选 × 3 秒 = 15 分钟，而一场战斗只有几十秒 —— 首轮定位还没
    跑完战斗就结束了（22:31 那次跑了 7 分钟无输出，只能 kill）。

    这里改成：
      第 1 拍：把每个候选的 512 字节一次读回来（300 个 ≈ 0.3 s，走同一个 TCP 连接）
      等 gap：让游戏跑几帧
      第 2 拍：再读一遍，逐地址比对字节
    变过的说明这块内存在被写 → 才值得花时间解码。命中通常 <30 个。
    """
    import time as _t
    raw1 = {}
    for a in hits:
        try:
            raw1[a] = bytes(rd.block_bin(a, 512))
        except Exception:
            pass
    _t.sleep(gap)
    moved = []
    for a, b1 in raw1.items():
        try:
            b2 = bytes(rd.block_bin(a, 512))
        except Exception:
            continue
        if b2 != b1:
            diff = sum(1 for x, y in zip(b1, b2) if x != y)
            moved.append((a, diff, b2))
    moved.sort(key=lambda x: -x[1])
    return moved[:keep]


def pick_live(rd, hits, sch, ticks=7, gap=0.30, keep=16):
    """轮转式活体甄别：每拍把所有候选各读一次，比较**字段级**变化。

    为什么不能只比字节：一个被反复覆写的序列化缓冲，字节每帧都在变（
    内容换成了别的东西），但解出来的字段是死的。23:05 那局就是这样：
    `变 493 字节` 却 50 帧 hp/cd 全不动，选中了假活体。

    为什么不能用 `PL.watch()` 逐个等：它是「盯着一个地址连读 secs 秒」，
    24 个候选 × 3 秒 = 72 秒，一场战斗几十秒根本等不起。
    这里改成轮转：每拍 24 次 block_bin（≈1.1 s），7 拍 ≈ 8 s 出结果。

    返回 [(addr, msg_addr, 变化字段集合, 字段数)]，按变化字段数降序。
    """
    import time as _t
    prev = {}
    moved = {h: set() for h in hits}
    best = {h: (None, 0, h) for h in hits}
    for _ in range(ticks):
        for h in hits:
            d, k, msg = PL.dec_wide(rd, h, sch, back=1024, span=2600, scan=1400)
            if not d:
                continue
            if k > best[h][1]:
                best[h] = (d, k, msg)
            s = dict(PL.sig(d))
            p = prev.get(h)
            if p is not None:
                for key in s:
                    if key in p and p[key] != s[key]:
                        moved[h].add(str(key))
            prev[h] = s
        _t.sleep(gap)
    out = []
    for h in hits:
        out.append((h, best[h][2], moved[h], best[h][1]))
    out.sort(key=lambda x: (-len(x[2]), -x[3]))
    return out[:keep]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=120.0)
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--addr", default=None)
    ap.add_argument("--out", default="")
    ap.add_argument("--refind", type=float, default=20.0)
    ap.add_argument("--secs", type=float, default=4.0)
    ap.add_argument("--gap", type=float, default=0.20)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--limit", type=int, default=600)
    ap.add_argument("--ticks", type=int, default=7)
    ap.add_argument("--hp-lo", type=int, default=50000)
    ap.add_argument("--hp-hi", type=int, default=3200000)
    a = ap.parse_args()

    tag = time.strftime("%H%M%S")
    out = a.out or os.path.join(HERE, "..", "models", "nn", "cap_%s.jsonl" % tag)
    sch = PF.load_schema()
    rd = NR.Reader()
    print("[cap] pid=%d  →  %s" % (int(R.pid()), os.path.abspath(out)), flush=True)

    addr = int(a.addr, 16) if a.addr else None
    if addr is None:
        print("[cap] 首轮定位中…", flush=True)
        t_s = time.time()
        hits = PL.find_jobs_any(rd, sch, a.min_mb, None, a.limit,
                                lo=a.hp_lo, hi=a.hp_hi)
        print("[cap] hp 模式（任意血量 %d~%d）命中 %d 个（%.1fs），两拍差分筛活…"
              % (a.hp_lo, a.hp_hi, len(hits), time.time() - t_s), flush=True)
        cand = quick_alive(rd, hits, sch, gap=max(0.30, a.gap), keep=40)
        print("[cap] 字节在动的 %d 个，轮转 %d 拍做字段级甄别…"
              % (len(cand), a.ticks), flush=True)
        ranked = pick_live(rd, [c[0] for c in cand], sch, ticks=a.ticks, gap=0.30)
        best = None
        for h, msg, mv, k in ranked:
            tag = "★活" if mv else "静止"
            print("   0x%-14x %2d 字段 变 %2d 个 %-42s %s"
                  % (h, k, len(mv), ",".join(sorted(mv)[:5])[:42], tag), flush=True)
            if mv and (best is None or len(mv) > best[0]):
                best = (len(mv), msg, mv)
        if best is None:
            print("[cap] 没有任何候选有字段级变化（战斗是否已经结束/还没开始？）")
            rd.close()
            return 1
        addr = best[1]
        print("[cap] 选定消息起点 0x%x  变化字段 %s"
              % (addr, ",".join(sorted(best[2]))[:80]), flush=True)

    dt = 1.0 / max(1.0, a.hz)
    t0 = time.time()
    nxt_refind = t0 + a.refind
    n = 0
    misfire = 0
    f = open(out, "w", encoding="utf-8")
    try:
        while time.time() - t0 < a.dur:
            ts = time.time()
            d, k = PL.dec_fixed(rd, addr, sch)
            if d and k >= 20:
                misfire = 0
                row = flat(d)
                row["t"] = round(ts - t0, 3)
                row["addr"] = "0x%x" % addr
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                n += 1
                if n % 50 == 0:
                    f.flush()
            else:
                misfire += 1
            if misfire >= 3 or time.time() >= nxt_refind:
                nxt_refind = time.time() + a.refind
                misfire = 0
                try:
                    # 消息整体平移时，会话起点会变；在 ±64 KB 内重找字段最多的起点。
                    d2, k2, nmsg = PL.dec_wide(rd, addr, sch, back=0x2000, span=0x4000, scan=0x1800)
                    if d2 and k2 >= 20 and nmsg != addr:
                        print("[cap] 平移 0x%x → 0x%x（%d 字段）" % (addr, nmsg, k2), flush=True)
                        addr = nmsg
                    elif k2 < 20:
                        na, nk = reanchor(rd, addr, sch)
                        if na and nk >= 8:
                            print("[cap] 重锚 0x%x → 0x%x(%d)" % (addr, na, nk), flush=True)
                            addr = na
                except Exception as e:
                    print("[cap] 重锚异常 %r" % (e,), flush=True)
            sl = dt - (time.time() - ts)
            if sl > 0:
                time.sleep(sl)
    finally:
        f.flush()
        f.close()
        rd.close()

    print("[cap] 采到 %d 拍 → %s" % (n, os.path.abspath(out)))
    return 0 if n else 1


if __name__ == "__main__":
    raise SystemExit(main())
