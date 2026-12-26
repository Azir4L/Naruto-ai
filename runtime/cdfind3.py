#!/usr/bin/env python
"""用 nrtcd 的值域两段交集定位各技能的 CD 槽，结果写 models/cd_field.json。

原理（实测有效，2026-11-03）：
    CD 是「剩余秒数」float：就绪=100.0，按下=满 CD，之后每秒 -1。
    所以：按下瞬间 ∈ [cd*0.97, cd*1.03]，gap(≈1s) 后 ∈ [cd-1.3, cd-0.7]。
    这个交集把 23339 个候选压到 2 个以内。

用法：
    py cdfind3.py --act 10 --cd 12       # 单个动作
    py cdfind3.py --all                  # 依次测 skill1/2/3、秘卷、通灵
    py cdfind3.py --all --gap 1000
"""
import os
import sys
import json
import time
import struct
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
BIN = "/data/local/tmp/nrtcd"
CACHE = os.path.join(HERE, "..", "models", "cd_field.json")

# 动作索引 → (名字, 官方 CD)
JOBS = [
    (10, "skill1", 12.0),
    (11, "skill2", 10.0),
    (12, "skill3", 12.0),
    (16, "scroll", 15.0),
    (15, "summon", 20.0),
    (13, "sub", 5.0),
]


def sh(cmd, timeout=240):
    p = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                       capture_output=True, text=True, timeout=timeout)
    return p.stdout or ""


def hunt(pid, act, cd, gap=1000, span=0.03):
    """值域两段交集。返回 [(addr, value)]。"""
    lo1, hi1 = cd * (1 - span), cd * (1 + span)
    lo2, hi2 = cd - 1.3, cd - 0.7
    cmd = ("su -c '%s --pid %d --trigger \"act1 %d\" --vh %.2f,%.2f --vh2 %.2f,%.2f "
           "--gap-ms %d --top 60'" % (BIN, pid, act, lo1, hi1, lo2, hi2, gap))
    out = sh(cmd)
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('{"pass1"'):
            d = json.loads(line)
            return [(int(x["addr"], 16), x["v"]) for x in d["addrs"]], d["pass1"], d["pass2"]
    return [], -1, -1


def verify(pid, addrs, act, seconds=6.0):
    """按一次，观察这批地址是不是「满 CD → 递减 → 就绪 100」。"""
    rd = S.reader()
    if rd.pid() != pid:
        rd.set_pid(pid)
    act_c = ActClient()

    def vals():
        out = []
        for a in addrs:
            raw, _ = rd.read_block(a, 4)
            out.append(struct.unpack("<f", raw[:4])[0])
        return out

    R.tap(*P.HUD_RESET)
    time.sleep(2.0)
    base = vals()
    act_c.send("act1 %d" % act)
    time.sleep(0.15)
    act_c.send("act1 8")
    seq = []
    t0 = time.time()
    while time.time() - t0 < seconds:
        seq.append(vals())
        time.sleep(0.7)
    return base, seq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--gap", type=int, default=1000)
    ap.add_argument("--span", type=float, default=0.03)
    args = ap.parse_args()

    pid = S._pid_int()
    print("pid %d" % pid)

    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except Exception:
        payload = {}
    payload.setdefault("map", {})
    payload["pid"] = pid

    jobs = JOBS if args.all else [(args.act, "act%d" % args.act, args.cd)]
    if args.all:
        jobs = JOBS

    for idx, name, cd in jobs:
        print("\n=== %s (act1 %d)  CD=%.0fs  gap=%dms ===" % (name, idx, cd, args.gap))
        R.tap(*P.HUD_RESET)
        time.sleep(2.0)
        P.summon_enemy()
        time.sleep(1.3)

        addrs, p1, p2 = hunt(pid, idx, cd, args.gap, args.span)
        print("  值域 hunt: pass1=%d -> pass2=%d" % (p1, p2))
        if not addrs:
            print("  !! 没有候选")
            continue
        for a, v in addrs[:6]:
            print("    %#x  v=%.4f" % (a, v))

        pool = [a for a, _ in addrs[:6]]
        base, seq = verify(pid, pool, idx, seconds=min(cd, 6.5))
        print("  复核（base / 逐拍）：")
        for k in range(len(pool)):
            row = [base[k]] + [s[k] for s in seq]
            print("    %#x  %s" % (pool[k], ["%.1f" % v for v in row]))

        # 挑「base 是 100 或 满 CD，且中途出现 1..cd 的递减，最后回到 100」的那个
        best = None
        for k, a in enumerate(pool):
            row = [base[k]] + [s[k] for s in seq]
            if max(row) < 50:     # 没出现哨兵 → 不是主槽
                continue
            mid = [v for v in row if 0.5 < v < cd + 1]
            if not mid:
                continue
            span_v = max(mid) - min(mid)
            if span_v < 1.0:
                continue
            if best is None or span_v > best[1]:
                best = (a, span_v, row)
        if best:
            payload["map"][name] = {"addr": "0x%x" % best[0], "cd": cd,
                                    "sample": ["%.1f" % v for v in best[2]]}
            print("  -> 选定 %#x  (span=%.1f)" % (best[0], best[1]))
        else:
            # 退而求其次：取 pass2 里第一个
            payload["map"][name] = {"addr": "0x%x" % pool[0], "cd": cd, "weak": True}
            print("  -> 只有弱候选 %#x" % pool[0])

    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print("\n=== 汇总 ===")
    for k, v in payload["map"].items():
        print("  %-7s %-14s CD %s" % (k, v["addr"], v.get("cd")))
    print("-> %s" % CACHE)


if __name__ == "__main__":
    main()
