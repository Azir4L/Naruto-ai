"""验证 `proto_find.py` 找到的 FighterState 命中里哪些是**活的**。

判据：间隔 dt 连读两拍同一地址，解析出 char_id / hp / mp / pos / skill*_cd；
把「所有字段都逐字节相同」的判成陈旧副本，「有字段在变」的判成实时序列化缓冲。

输出还会把每个候选的**九宫格判定框**（be_hit_boxes / hit_boxes）与保护等级打出来
—— 那是用户从 2026-11-05 起一直要的 9 槽位判定框，官方 schema 里就有。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import relaunch as R      # noqa: E402
import pos_quat as PQ     # noqa: E402
import proto_find as PF   # noqa: E402

MAXB = 256 * 1024
HP_FULL = 3105960


def scan(min_mb=4.0, hps=None):
    hps = hps or [HP_FULL]
    pid = R.pid()
    rd = nrtread.open_reader()
    print("[live] pid=%s" % pid)
    hits = PF.find(rd, hps, min_mb)
    return rd, hits


def snap(rd, addr, back=96, fwd=512):
    try:
        return rd.block_bin(max(0, addr - back), back + fwd)
    except Exception:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--gap", type=float, default=0.35)
    ap.add_argument("--hp", nargs="*", type=int, default=[HP_FULL])
    a = ap.parse_args(argv)

    rd, hits = scan(a.min_mb, a.hp)
    if not hits:
        print("!! 没有命中")
        return 1

    sch = PF.load_schema()
    back = 96
    before = []
    for addr, nm in hits:
        buf = snap(rd, addr, back, 512)
        before.append((addr, nm, buf))
    time.sleep(a.gap)
    after = [snap(rd, addr, back, 512) for addr, _, _ in before]

    live = []
    for (addr, nm, b0), b1 in zip(before, after):
        if b0 is None or b1 is None:
            continue
        same = (b0 == b1)
        d0 = PF.decode_fighter(b0[back:], sch)
        d1 = PF.decode_fighter(b1[back:], sch)
        changed = sorted(k for k in set(d0) | set(d1) if d0.get(k) != d1.get(k))
        tag = "活" if changed else "陈旧"
        if changed:
            live.append((addr, d1, changed))
        print("\n[%s] %#x  %s" % (tag, addr, nm))
        if changed:
            print("   变化字段(%d): %s" % (len(changed), ", ".join(changed[:16])))
        for k in ("char_id", "hp", "mp", "dir", "protection_level",
                  "can_be_hit", "is_liedown", "can_be_move", "stun_frame",
                  "skill1_cd", "skill2_cd", "substitute_cd",
                  "skill1_skill_left", "skill2_skill_left", "skill3_skill_left"):
            if k in d1:
                print("   %-20s %s" % (k, d1[k]))
        for k in ("pos", "be_hit_boxes", "hit_boxes", "buff_infos", "element_infos", "cur_skill"):
            if k in d1:
                v = d1[k]
                s = json.dumps(v, ensure_ascii=False)[:220]
                print("   %-20s %s" % (k, s))

    print("\n==== 汇总：活 %d / 共 %d ====" % (len(live), len(before)))
    for addr, d, ch in live:
        print("  %#x  char_id=%s mp=%s pos=%s 变动 %d 个字段"
              % (addr, d.get("char_id"), d.get("mp"),
                 json.dumps(d.get("pos"), ensure_ascii=False)[:60], len(ch)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
