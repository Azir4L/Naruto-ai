"""奥义点内存定位 v20 —— **arena 段内渐进收窄 + 每步事件确认**。

为什么是这一版
==============
v19 用全量 rw（2.5 GB / 41 s）建候选集，扫描期间游戏直接崩了（pid 26173 → 31261）。
v18 的 `--control` 也证明：84 秒的全量扫描期间状态一定会变。

所以把范围压到 **fighter 所在的 Lua arena 段**（约 150 MB，单趟 2~3 s），
这样「读一趟」和「状态保持」能同时成立。

三条硬约束（用户 m11943 的要求）
================================
1. 每次读内存**之前**，先用视觉确认奥义点真的到了期望值（连续两次读数一致）。
2. 事件不成立就**立刻放弃本轮**，并在日志里写「事件未发生」，不做任何推断。
3. 读完之后**再确认一次**。前后都确认过，才认为这一趟采样属于同一个状态。

用法
----
    py orb_arena.py --probe                # 看 arena 段大小、单趟耗时
    py orb_arena.py --run --cycles 5       # 交替 4→3→4→3… 渐进收窄
    py orb_arena.py --run --cycles 5 --wide  # 扫 int32 ∈ {0..4}（防编码不是「点数」）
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
OUT = os.path.join(MODELS, "orb_arena.json")
SUB_BTN = 4
GAP = 0.16
SLOT = 4


# ---------------------------------------------------------------- 段

def seg_of(pid, addr):
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        if a <= addr < b:
            return a, b - a
    return None


def arena():
    pid = S._pid_int()
    rec = S.load()
    if not rec:
        raise SystemExit("没有 fighter 缓存，先跑 arena.py")
    cur = rec["self_cur"]
    s = seg_of(pid, cur)
    if not s:
        raise SystemExit("self_cur 0x%x 不在任何 rw 段" % cur)
    return pid, s[0], s[1]


# ---------------------------------------------------------------- 状态

def orbs_stable(expect, tries=16, gap=GAP):
    """连续两次视觉读数都 == expect 才算到位。返回 (ok, n, detail)。"""
    last = None
    for _ in range(tries):
        st = F.state()
        n, det = st["orbs"], st["orbs_detail"]
        if n == expect and last == expect:
            return True, n, det
        last = n
        time.sleep(gap)
    st = F.state()
    return False, st["orbs"], st["orbs_detail"]


def fmt(det):
    return ["%.2f" % v for v in det]


# ---------------------------------------------------------------- 动作

def do_sub(act):
    """受击后立刻点替身，直到视觉确认点数下降。"""
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.35)
    before = F.state()["orbs"]
    t0 = time.time()
    got = None
    while time.time() - t0 < 6.0:
        act.send("tap %d" % SUB_BTN)
        time.sleep(0.07)
        n = F.state()["orbs"]
        if n < before:
            got = n
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    return got


def do_hit(act):
    """命中一次让点数 +1。"""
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
    time.sleep(0.35)


# ---------------------------------------------------------------- 读

def read_seg(rd, lo, ln, chunk_mb=32):
    """把整个 arena 段读回来。返回 int32 ndarray（ln/4 个）。"""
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
            out[pos // SLOT: (pos + n) // SLOT] = 0
        else:
            v = np.frombuffer(buf[:n], dtype=np.int32)
            out[pos // SLOT: pos // SLOT + v.size] = v
        pos += n
    return out


# ---------------------------------------------------------------- 主流程

def run(cycles=5, wide=False):
    pid, lo, ln = arena()
    rd = S.reader()
    import nrtnet
    act = nrtnet.ActClient()

    print("[arena] pid=%d  段 0x%x  %.1f MB  %d 个 int32 槽"
          % (pid, lo, ln / 1048576, ln // SLOT))

    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.4)
    ok, n, det = orbs_stable(4)
    if not ok:
        act.close()
        raise SystemExit("起点不是 4（orbs=%d %s），先 arena.py 归位" % (n, fmt(det)))
    print("[init] orbs=4 已确认 %s" % fmt(det))

    idx = None          # 存活候选（槽下标）
    series = []
    try:
        for c in range(cycles * 2):
            want = 4 if c % 2 == 0 else 3

            if c:
                got = do_sub(act) if want == 3 else do_hit(act)
                if got is None and want == 3:
                    print("  [%d] !! 替身没生效 → 放弃本轮，不做推断" % c)
                    break
                ok, n, det = orbs_stable(want)
                if not ok:
                    print("  [%d] !! 事件未达成（要 %d，实际 %d %s）→ 放弃"
                          % (c, want, n, fmt(det)))
                    break

            t0 = time.time()
            vals = read_seg(rd, lo, ln)
            dt = time.time() - t0

            ok2, n2, det2 = orbs_stable(want, tries=4)
            if not ok2:
                print("  [%d] !! 读的过程中状态变了（%d）→ 本趟作废" % (c, n2))
                break

            series.append(want)
            if idx is None:
                if wide:
                    keep = (vals >= 0) & (vals <= 4)
                else:
                    keep = (vals == want)
                idx = np.nonzero(keep)[0]
            else:
                idx = idx[vals[idx] == want]
            print("  [%d] orbs=%d %s  读 %.2fs  → 剩 %d"
                  % (c, want, fmt(det2), dt, idx.size))
            if idx.size == 0:
                print("  => arena 段内没有槽在 t=%d 精确等于 %d" % (c, want))
                break
            if idx.size <= 30:
                print("     %s" % ["0x%x" % (lo + int(i) * SLOT) for i in idx[:20]])
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    print("\n=== 结果 ===")
    print("视觉确认序列 %s" % series)
    if idx is None:
        print("没有完成任何一趟")
        return []
    rows = ["0x%x" % (lo + int(i) * SLOT) for i in idx[:200]]
    print("存活 %d 个" % len(rows))
    for r_ in rows[:30]:
        print("  ★ %s" % r_)
    os.makedirs(MODELS, exist_ok=True)
    json.dump({"seg": "0x%x" % lo, "size_mb": ln / 1048576, "series": series,
               "cands": rows, "total": len(rows)},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("写入 %s" % OUT)
    return rows


def probe():
    pid, lo, ln = arena()
    rd = S.reader()
    print("[arena] pid=%d  段 0x%x  %.1f MB  %d 槽" % (pid, lo, ln / 1048576, ln // SLOT))
    t0 = time.time()
    vals = read_seg(rd, lo, ln)
    dt = time.time() - t0
    print("[probe] 单趟读 %.2fs  (%.1f MB/s)" % (dt, ln / 1048576 / dt))
    u, c = np.unique(vals, return_counts=True)
    top = sorted(zip(c.tolist(), u.tolist()), reverse=True)[:8]
    print("[probe] 值分布 top %s" % ["%d×%d" % (cnt, v) for cnt, v in top])
    for want in (0, 1, 2, 3, 4):
        print("        == %d : %d 个" % (want, int((vals == want).sum())))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--cycles", type=int, default=5)
    ap.add_argument("--wide", action="store_true")
    args = ap.parse_args()
    if args.probe:
        probe()
    elif args.run:
        run(cycles=args.cycles, wide=args.wide)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
