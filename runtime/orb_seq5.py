"""奥义点 v21 —— **含复位全程的 5 段序列匹配**，并检查是否有「多副本」。

v20 找到 `0x7da69ceb8108`：替身 −1、命中 +1 完全同步（12/15），
但**复位补满时不动**（仍是 3），说明它不是唯一的写入点，或者存在多个副本。

本脚本要求更严的序列：
    S0 复位 → 4
    S1 替身 → 3
    S2 命中 → 4
    S3 替身 → 3
    S4 复位 → 4
即 `4,3,4,3,4`，把「复位补满也必须同步」写进判据。
一个槽只要在复位那一步没跟上，就会被筛掉。

同时对**局部邻域**做同样检查（±64 KB），因为血量字段就是「主字段 + 多副本」的布局，
奥义点很可能也是。

用法
----
    py orb_seq5.py --run
    py orb_seq5.py --run --window-kb 64
"""
import argparse
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "orb_seq5.json")
SLOT = 4
SUB_BTN = 4
KNOWN = 0x7da69ceb8108


def arena():
    pid = S._pid_int()
    rec = S.load()
    if not rec:
        raise SystemExit("没有 fighter 缓存，先跑 arena.py")
    cur = rec["self_cur"]
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        if a <= cur < b:
            return pid, a, b - a
    raise SystemExit("self_cur 不在 rw 段")


def read_seg(rd, lo, ln, chunk_mb=32):
    step = chunk_mb * 1048576
    want = ln // SLOT
    out = np.empty(want, dtype=np.int32)
    pos = 0
    while pos < ln:
        n = min(step, ln - pos)
        try:
            buf, bad = rd.read_block(lo + pos, n)
        except Exception:
            buf, bad = b"", n // 262144
        if bad * 262144 > n * 0.5 or len(buf) < n:
            out[pos // SLOT:(pos + n) // SLOT] = 0
        else:
            v = np.frombuffer(buf[:n], dtype=np.int32)
            out[pos // SLOT:pos // SLOT + v.size] = v
        pos += n
    return out


def orbs_stable(expect, tries=16, gap=0.16):
    last = None
    for _ in range(tries):
        n = F.state()["orbs"]
        if n == expect and last == expect:
            return True, n
        last = n
        time.sleep(gap)
    return False, F.state()["orbs"]


def sub_once(act):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.35)
    before = F.state()["orbs"]
    t0 = time.time()
    while time.time() - t0 < 6.0:
        act.send("tap %d" % SUB_BTN)
        time.sleep(0.07)
        if F.state()["orbs"] < before:
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)


def hit_once(act):
    P.summon_enemy()
    time.sleep(0.45)
    base = S.read(validate=False, with_orbs=False)["opp"]["ratio"]
    act.send("tap 1")
    t0 = time.time()
    while time.time() - t0 < 1.8:
        q = S.read(validate=False, with_orbs=False)
        if q and (base - q["opp"]["ratio"]) > 0.0015:
            break
        time.sleep(0.02)
    time.sleep(0.4)


def run(window_kb=64, cycles=1):
    pid, lo, ln = arena()
    rd = S.reader()
    import nrtnet
    act = nrtnet.ActClient()
    print("[arena] pid=%d  段 0x%x  %.1f MB" % (pid, lo, ln / 1048576))

    steps = [
        ("复位", 4, lambda: R.tap(*P.HUD_RESET, wait=1.5)),
        ("替身", 3, lambda: sub_once(act)),
        ("命中", 4, lambda: hit_once(act)),
        ("替身", 3, lambda: sub_once(act)),
        ("复位", 4, lambda: R.tap(*P.HUD_RESET, wait=1.5)),
    ]

    snaps = []
    seq = []
    try:
        P.set_switch(P.SW_INF_FIRE, False)
        P.set_switch(P.SW_ENEMY_ATK, False)
        for rep in range(cycles):
            for name, want, fn in steps:
                fn()
                ok, n = orbs_stable(want)
                if not ok:
                    print("  !! %s 没到 %d（实际 %d）→ 终止，不做推断" % (name, want, n))
                    raise SystemExit(1)
                t0 = time.time()
                vals = read_seg(rd, lo, ln)
                dt = time.time() - t0
                ok2, n2 = orbs_stable(want, tries=4)
                if not ok2:
                    print("  !! %s 读取期间状态变了（%d）→ 终止" % (name, n2))
                    raise SystemExit(1)
                snaps.append(vals)
                seq.append(want)
                det = F.state()["orbs_detail"]
                print("  [%d] %-4s → orbs=%d %s  读 %.2fs"
                      % (len(seq) - 1, name, want,
                         ["%.2f" % v for v in det], dt))
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    M = np.stack(snaps, axis=1)          # (N, T)
    want = np.array(seq, dtype=np.int32)
    print("\n[seq] %s" % want.tolist())

    ok = np.ones(M.shape[0], dtype=bool)
    for t in range(want.size):
        ok &= (M[:, t] == want[t])
        print("  t=%d 需要 ==%d → 剩 %d" % (t, want[t], int(ok.sum())))
        if ok.sum() == 0:
            break
    idx = np.nonzero(ok)[0]
    print("\n存活 %d 个" % idx.size)
    rows = []
    for i in idx[:60]:
        a = lo + int(i) * SLOT
        rows.append("0x%x" % a)
        print("  ★ 0x%x" % a)

    # 邻域检查
    print("\n[邻域 ±%d KB 内该地址附近]" % window_kb)
    centre = None
    for i in idx:
        a = lo + int(i) * SLOT
        if abs(a - KNOWN) < window_kb * 1024:
            centre = a
            break
    if centre is not None:
        ar = (KNOWN - lo) // SLOT
        for d in range(-8, 9):
            j = ar + d
            if 0 <= j < M.shape[0]:
                print("    %+5d  0x%x  %s"
                      % (d * SLOT, lo + j * SLOT,
                         M[j].tolist()))

    os.makedirs(MODELS, exist_ok=True)
    json.dump({"seq": want.tolist(), "cands": rows, "total": int(idx.size)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("写入 %s" % OUT)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--window-kb", type=int, default=64)
    ap.add_argument("--cycles", type=int, default=1)
    args = ap.parse_args()
    if args.run:
        run(args.window_kb, args.cycles)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
