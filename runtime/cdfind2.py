#!/usr/bin/env python
"""按「就绪哨兵 100.0」批量定位所有技能的 CD 槽。

已确认的事实（2026-11-03 实测）：
    skill1 的 CD 槽 = 0x7da81ad3c100（float）
        就绪时 = 100.000
        按下后 = 12.000，每秒 -1，到 0.000 后再下一次按下重新置位
    这是「剩余秒数」，不是比例。

本脚本做的事：
    1. 定位该地址所在的 rw 段
    2. 先记录段内所有 == 100.0 的 float 地址（就绪哨兵）
    3. 逐个动作（skill1/2/3、秘卷、通灵）各按一次，看哪些哨兵落到 10~25 的秒数
    4. 输出 动作 → 地址 / 满 CD 秒数 的映射，存 models/cd_field.json

用法：py cdfind2.py [--addr 0x7da81ad3c100]
"""
import os
import sys
import time
import json
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import relaunch as R
import panel as P
import pos_mem
from nrtnet import ActClient

OUT = os.path.join(HERE, "..", "models", "cd_field.json")
KNOWN = 0x7da81ad3c100

# 动作索引 → (名字, 期望 CD)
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


def seg_of(pid, addr):
    cp = R.su("cat /proc/%d/maps" % pid)
    txt = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(txt, bytes):
        txt = txt.decode(errors="replace")
    for line in txt.splitlines():
        p = line.split()
        if len(p) < 2:
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if lo <= addr < hi:
            return lo, hi - lo, (p[-1] if len(p) > 5 else "[anon]")
    raise SystemExit("地址不在任何段内")


def read_floats(rd, lo, ln):
    raw, _bad = rd.read_block(lo, ln, chunk=256 * 1024)
    m = len(raw) // 4 * 4
    return np.frombuffer(raw[:m], dtype="<f4")


def read_at(rd, addrs):
    """一次批量读一串 float 地址。"""
    out = []
    for a in addrs:
        raw, _ = rd.read_block(a, 4)
        out.append(struct.unpack("<f", raw[:4])[0])
    return out


def sentinels(rd, lo, ln, val=100.0):
    a = read_floats(rd, lo, ln)
    idx = np.where(a == np.float32(val))[0]
    return [lo + int(i) * 4 for i in idx], len(a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="0x%x" % KNOWN)
    ap.add_argument("--val", type=float, default=100.0)
    args = ap.parse_args()

    rd, pid = reader()
    addr = int(args.addr, 16)
    lo, ln, nm = seg_of(pid, addr)
    print("pid %d  CD 槽 %#x 所在段 %#x  %.1f MB  %s" % (pid, addr, lo, ln / 1048576, nm))

    R.tap(*P.HUD_RESET)
    time.sleep(1.8)

    sent, total = sentinels(rd, lo, ln, args.val)
    print("段内 float 总数 %d，其中 == %.0f 的哨兵 %d 个" % (total, args.val, len(sent)))
    if not sent:
        raise SystemExit("没有哨兵，先确认 %#x 确实读到 100" % addr)

    before = read_at(rd, sent)
    act = ActClient()
    found = {}

    for idx, name, cd_exp in ACTS:
        print("\n--- 触发 %s (act1 %d)，期望 CD %.0fs ---" % (name, idx, cd_exp))
        act.send("act1 %d" % idx)
        time.sleep(1.3)
        act.send("act1 8")
        time.sleep(0.2)
        now = read_at(rd, sent)
        drops = []
        for a, b, v in zip(sent, before, now):
            # 从 100 掉到 1~25 的秒数 → 这就是这个动作的 CD
            if b == args.val and 1.0 < v < 25.0:
                drops.append((a, v))
        print("  掉下来的哨兵 %d 个：" % len(drops))
        for a, v in drops[:10]:
            print("    %#x  -> %7.3f s" % (a, v))
        if drops:
            drops.sort(key=lambda x: -x[1])
            found[name] = {"addr": "0x%x" % drops[0][0], "cd": drops[0][1],
                           "all": ["0x%x" % a for a, _ in drops[:20]]}
        # 让它自然冷却（或者复位清 CD）
        R.tap(*P.HUD_RESET)
        time.sleep(1.9)
        before = read_at(rd, sent)

    print("\n=== 汇总 ===")
    for k, v in found.items():
        print("  %-7s %s  满 CD %.2f s" % (k, v["addr"], v["cd"]))

    if found:
        payload = {"pid": pid, "seg": "0x%x" % lo, "sentinel": args.val,
                   "known_skill1": "0x%x" % addr, "map": found}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("\n-> %s" % OUT)


if __name__ == "__main__":
    main()
