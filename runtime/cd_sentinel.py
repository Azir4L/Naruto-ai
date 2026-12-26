#!/usr/bin/env python
"""定位技能 / 秘卷 / 通灵的 CD 槽（哨兵法，批量读）。

已确认的 CD 形态（2026-11-03 实测，skill1）：
    就绪  = 100.0（哨兵）
    按下  = 满 CD 秒数（12.0），之后每秒 -1
    归零  = 0.0，之后下一次可用时回到 100.0

做法（快，且不压内存）：
    1. 在 arena 段里一次性扫出所有 float == 100.0 的地址（哨兵）
    2. 用 nrtread 的 F 命令**批量**读这批地址（200 个/包，毫秒级）
    3. 逐个动作按一次，看哪个哨兵从 100 掉到 8~25 的秒数
    4. 复位清 CD，继续下一个动作

用法：
    py cd_sentinel.py                 # 扫全部动作
    py cd_sentinel.py --act 10        # 只测 skill1
    py cd_sentinel.py --seg all       # 扫全部 rw 段（慢，但可能更全）
"""
import os
import sys
import time
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

OUT = os.path.join(HERE, "..", "models", "cd_field.json")
SENT = np.float32(100.0)

ACTS = [
    (10, "skill1", 12.0),
    (11, "skill2", 10.0),
    (12, "skill3", 12.0),
    (16, "scroll", 15.0),
    (15, "summon", 20.0),
]


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def rw_segs(pid, max_mb=None):
    cp = R.su("cat /proc/%d/maps" % pid)
    txt = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(txt, bytes):
        txt = txt.decode(errors="replace")
    rows = []
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2 or "r" not in p[1] or "w" not in p[1]:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        sz = hi - lo
        if max_mb and sz / 1048576 > max_mb:
            continue
        rows.append((lo, sz, p[-1] if len(p) > 5 else "[anon]"))
    rows.sort(key=lambda r: -r[1])
    return rows


def arena_seg(pid):
    rec = S.load()
    a = rec.get("self_cur") or rec.get("self")
    a = int(a, 16) if isinstance(a, str) else int(a)
    for lo, ln, nm in rw_segs(pid):
        if lo <= a < lo + ln:
            return [(lo, ln, nm)]
    raise SystemExit("找不到 fighter 段")


def scan_sentinels(rd, segs, val=SENT):
    """扫出段内所有 float == val 的地址。"""
    out = []
    for lo, ln, nm in segs:
        raw, _bad = rd.read_block(lo, ln, chunk=256 * 1024)
        m = len(raw) // 4 * 4
        a = np.frombuffer(raw[:m], dtype="<f4")
        idx = np.where(a == val)[0]
        for i in idx:
            out.append(lo + int(i) * 4)
    return out


def batch_f32(rd, addrs):
    out = []
    for i in range(0, len(addrs), 200):
        out.extend(rd.read_f32(addrs[i:i + 200]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=0, help="0 = 全部动作")
    ap.add_argument("--seg", default="arena", choices=["arena", "all"])
    ap.add_argument("--max-mb", type=float, default=48.0)
    ap.add_argument("--max-sent", type=int, default=4000)
    args = ap.parse_args()

    rd, pid = reader()
    segs = arena_seg(pid) if args.seg == "arena" else \
        rw_segs(pid, max_mb=args.max_mb)
    print("pid %d  %d 段 / %.1f MB" % (pid, len(segs), sum(s[1] for s in segs) / 1048576))

    sent = scan_sentinels(rd, segs)
    print("float == 100.0 的哨兵 %d 个" % len(sent))
    if len(sent) > args.max_sent:
        print("  太多，取前 %d 个（按地址）" % args.max_sent)
        sent = sent[:args.max_sent]
    if not sent:
        raise SystemExit("没有哨兵 —— 先确认技能都在就绪态（复位一次）")

    act = ActClient()
    todo = [a for a in ACTS if args.act in (0, a[0])]
    found = {}

    for idx, name, cd_exp in todo:
        print("\n--- %s (act1 %d) 期望 CD %.0fs ---" % (name, idx, cd_exp))
        R.tap(*P.HUD_RESET)
        time.sleep(2.0)
        P.summon_enemy()
        time.sleep(1.3)

        before = batch_f32(rd, sent)
        ready = [a for a, v in zip(sent, before) if v == 100.0]
        if not ready:
            print("  !! 复位后没有就绪哨兵，跳过")
            continue

        act.send("act1 %d" % idx)
        time.sleep(0.15)
        act.send("act1 8")
        time.sleep(0.5)
        after = batch_f32(rd, ready)

        drops = [(a, v) for a, v in zip(ready, after) if 1.0 < v < 26.0]
        print("  就绪哨兵 %d 个 → 掉下来的 %d 个" % (len(ready), len(drops)))
        drops.sort(key=lambda x: -x[1])
        for a, v in drops[:8]:
            print("    %#x  -> %7.3f s" % (a, v))
        if drops:
            found[name] = {"addr": "0x%x" % drops[0][0], "cd": cd_exp,
                           "observed": drops[0][1],
                           "all": ["0x%x" % a for a, _ in drops[:12]]}

    print("\n=== 汇总 ===")
    for k, v in found.items():
        print("  %-7s %-14s 满 CD %.0fs（实测 %.2f）" % (k, v["addr"], v["cd"], v["observed"]))

    if found:
        try:
            with open(OUT, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            payload = {}
        payload["pid"] = pid
        payload.setdefault("map", {}).update(found)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
