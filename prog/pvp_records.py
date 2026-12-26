# -*- coding: utf-8 -*-
"""按【字节层面】00 00 切记录，提取 <player, type, args> —— 这是录像的真实记录格式。

★ 关键教训（本轮踩的坑）：
  按 varint 切会把记录边界吃掉一位：某条记录的末字节 0xCA 需要后续字节才成 varint，
  于是它把下一个记录的首字节 0x00 吃掉了 → 看起来像「2, 74, 0」这种尾巴。
  **必须在字节层面用 b"\\x00\\x00" 切，再对每条记录单独解 varint。**

已看清的结构（pvp_deep.py 的 hex）：
  记录 A = `01 01 01 90 01 02 ca`          → player=1, type=144, 后随 02 ca
  记录 C = `01 02 01 90 01 02 ca`          → player=2, type=144（只差第 2 字节）
  记录 B = `01 01 01 f3 03 00 01 01 40`    → player=1, type=499, 帧号=1
  记录 D = `01 01 01 f3 03 00 02 01 40`    → player=1, type=499, 帧号=2
  → 前 3 字节固定 `01 <player> 01`，第 4 字节起是 varint type，之后是参数。
  → **499 = 逐帧同步事件，参数就是帧号，且逐帧递增（1,2,3,...）**

本脚本要给出：
  1. 记录数 / 类型直方图 / player 分布
  2. 499 事件的帧号是否稠密（每个整数都出现）→ 判「是不是逐帧输入日志」
  3. 帧号上界 vs 时长（round_time）→ 判「帧率是多少」
  4. 非 499 事件（= 真实操作）的类型分布 → 那些就是动作 id 候选
"""
import collections
import glob
import io
import os
import sys

sys.path.insert(0, os.path.abspath("."))
from rec_strict import rv, parse


def varints(b):
    out = []
    i = 0
    n = len(b)
    while i < n:
        v, s, j = 0, 0, 0
        while i < n and j < 10:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            j += 1
            if not (c & 0x80):
                break
        out.append(v)
    return out


def records_of(blob):
    """字节层面按 00 00 切，返回非空记录列表。"""
    parts = blob.split(b"\x00\x00")
    return [p for p in parts if p]


def decode_rec(rec):
    """返回 (player, type, args)。前 3 字节是 `01 <player> 01`。"""
    if len(rec) < 4 or rec[0] != 0x01:
        return None
    player = rec[1]
    v = varints(rec[3:])
    if not v:
        return None
    return player, v[0], v[1:]


def load_pvp(path):
    raw = io.open(path, "rb").read()
    top = parse(raw)[0]
    f3s = [v for f, w, v in top if f == 3 and w == 2]
    out = []
    for f3 in f3s:
        i = 0
        while i < len(f3) and f3[i] == 0x0A:
            L, j = rv(f3, i + 1)
            seg = f3[j:j + L]
            if len(seg) >= 2 and seg[0] == 0x0A:
                L2, j2 = rv(seg, 1)
                seg = seg[j2:j2 + L2]
            out.append(seg)
            i = j + L
    return out


def main():
    files = sorted(glob.glob("../.cap/rec/*.pvp")) + sorted(glob.glob("../.cap/rec/pvp*.bin"))
    if not files:
        print("没有 .pvp 文件")
        return
    print("文件: %s\n" % [os.path.basename(f) for f in files])

    all_types = collections.Counter()
    all_players = collections.Counter()
    seq_by_player = collections.defaultdict(list)
    total_recs = 0

    for fp in files:
        segs = load_pvp(fp)
        for si, seg in enumerate(segs):
            recs = records_of(seg)
            total_recs += len(recs)
            for rec in recs:
                d = decode_rec(rec)
                if not d:
                    continue
                pl, ty, args = d
                all_players[pl] += 1
                all_types[ty] += 1
                if ty == 499 and args:
                    seq_by_player[pl].append(args[0])

    print("总记录 %d" % total_recs)
    print("player 分布: %s" % all_players.most_common(8))
    print("\n=== type 直方图 top 24 ===")
    for ty, n in all_types.most_common(24):
        print("  type %-6d × %d" % (ty, n))

    print("\n=== 499（帧同步）帧号分析 ===")
    for pl in sorted(seq_by_player)[:4]:
        s = seq_by_player[pl]
        if not s:
            continue
        s2 = sorted(s)
        dens = len(set(s2)) / (s2[-1] - s2[0] + 1) if s2[-1] > s2[0] else 0
        print("  player %d: 帧号 %d..%d  条数 %d  唯一 %d  稠密度 %.3f" %
              (pl, s2[0], s2[-1], len(s2), len(set(s2)), dens))

    print("\n=== 非 499 事件（= 真实操作）的 type 分布 top 24 ===")
    ops = collections.Counter({k: v for k, v in all_types.items() if k != 499})
    for ty, n in ops.most_common(24):
        print("  type %-6d × %d" % (ty, n))
    print("  非 499 事件合计 %d / %d（%.1f%%）" %
          (sum(ops.values()), sum(all_types.values()),
           100.0 * sum(ops.values()) / max(1, sum(all_types.values()))))


if __name__ == "__main__":
    main()
