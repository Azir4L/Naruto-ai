"""CD 内存重定位 v3：反着找。

## v1/v2 都失败的根因（2026-11-04）
- v1「扫→按→扫」：第 2 遍全段扫描要 31 s，而 skill1 CD 只有 12 s → 扫完早归零。
- v2「先收全部 100.0 哨兵 → 按下后批量读」：93 万个哨兵里按下后只有 45 个离开 100.0，
  且没有一个是 12.0 档 —— 说明**本版本 CD 字段并不从 100.0 起跳**（至少不是全部技能），
  「就绪=100 哨兵」这条早前的结论只对某个技能成立（`cd_field.json` 里只有 skill1/2/3 有地址，
  而且都是旧的 pid）。

## v3 思路：先用「值域」圈定，再用「时间行为」确认
  1. 全 rw 段扫一遍 float32 ∈ [cd-4.5, cd+0.6]（例如 12s 技能 → [7.5, 12.6]），
     拿到候选地址（一次性，不依赖按下时机）；
  2. 等 14 s 让任何旧 CD 归零/复位；
  3. 按下技能，然后**对候选地址做 0.4 s 一拍、共 12 拍的批量读**（read_f32，几万地址 < 1 s/拍）；
  4. 判据：12 拍里单调不增、首拍在 (cd-5, cd+1)、末拍比首拍小 3 以上、且每秒降幅 ∈ (0.5, 1.6)；
  5. 复验：等 CD 走完后再按一次，看是否**重现同一条曲线**。

## 用法
    py cd_reloc2.py --act 10 --cd 12 --min-mb 4
    py cd_reloc2.py --act 10 --cd 12 --min-mb 4 --apply --name skill1

⚠ 跑之前必须停掉 dashboard：设备侧 nrtread 串行 accept。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

CACHE = os.path.join(HERE, "..", "models", "cd_field.json")
OUT = os.path.join(HERE, "..", "models", "cd_reloc2.json")
MAXB = 256 * 1024
BATCH = 400

SKIP_SUFFIX = (".so", ".oat", ".odex", ".vdex", ".apk", ".jar", ".ttf", ".dat",
               ".bin", ".pak", ".bundle", ".assets", ".tmp", ".art", ".dex")


def maps(pid):
    cp = R.su("cat /proc/%d/maps" % pid)
    t = cp.stdout if hasattr(cp, "stdout") else cp
    if isinstance(t, bytes):
        t = t.decode(errors="replace")
    out = []
    for line in t.splitlines():
        p = line.split()
        if len(p) < 2:
            continue
        if "r" not in p[1] or "w" not in p[1]:
            continue
        name = p[5] if len(p) > 5 else ""
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        out.append((lo, hi - lo, name))
    return out


def pick_segments(pid, min_mb, max_mb):
    segs = []
    for lo, ln, name in maps(pid):
        mb = ln / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        if name.startswith("[") or name.endswith(SKIP_SUFFIX):
            continue
        segs.append((lo, ln))
    segs.sort(key=lambda s: -s[1])
    return segs


def scan_range(rd, segs, lo_v, hi_v):
    """返回绝对地址数组：float32 ∈ [lo_v, hi_v]。"""
    parts = []
    total = sum(s[1] for s in segs)
    done = 0
    t0 = time.time()
    for i, (lo, ln) in enumerate(segs):
        raw, bad = rd.read_block(lo, ln, chunk=MAXB)
        a = np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4")
        idx = np.where((a >= np.float32(lo_v)) & (a <= np.float32(hi_v)))[0].astype(np.int64)
        if idx.size:
            parts.append(lo + idx * 4)
        done += ln
        print("  [%2d/%d] %#x %6.1f MB  +%-7d 累计 %5.1f/%5.1f MB %.1fs%s"
              % (i + 1, len(segs), lo, ln / 1048576.0, idx.size,
                 done / 1048576.0, total / 1048576.0, time.time() - t0,
                 ("  bad=%d" % bad) if bad else ""), flush=True)
    return np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)


def read_many(rd, addrs):
    out = np.empty(len(addrs), dtype=np.float32)
    for i in range(0, len(addrs), BATCH):
        chunk = addrs[i:i + BATCH].tolist()
        out[i:i + len(chunk)] = np.array(rd.read_f32(chunk), dtype=np.float32)
    return out


def fire(act_idx):
    c = ActClient()
    c.send("act1 %d" % act_idx)
    time.sleep(0.20)
    c.send("act1 8")


def hpv():
    try:
        import htable as HT
        return HT.read_pair()[2]
    except Exception:
        return None


def sample_series(rd, addrs, n=12, period=0.40, act=None):
    """按技能后连拍 n 次，返回 (n, k) 的矩阵与时间戳。"""
    if act is not None:
        fire(act)
    rows, ts = [], []
    t0 = time.time()
    for i in range(n):
        rows.append(read_many(rd, addrs))
        ts.append(time.time() - t0)
        if i < n - 1:
            d = period - (time.time() - t0 - sum(
                [0] * 0)) if False else None
            el = time.time() - t0
            time.sleep(max(0.0, period * (i + 1) - el))
    return np.vstack(rows), np.array(ts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-mb", type=float, default=600.0)
    ap.add_argument("--low", type=float, default=None, help="值域下界，默认 cd-4.5")
    ap.add_argument("--high", type=float, default=None, help="值域上界，默认 cd+0.6")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--period", type=float, default=0.40)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    lo_v = args.low if args.low is not None else max(0.0, args.cd - 4.5)
    hi_v = args.high if args.high is not None else args.cd + 0.6

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)

    segs = pick_segments(pid, args.min_mb, args.max_mb)
    print("pid %d  %d 段  %.1f MB  值域 [%.2f, %.2f]"
          % (pid, len(segs), sum(s[1] for s in segs) / 1048576.0, lo_v, hi_v))

    print("\n=== 扫值域 ===")
    cand = scan_range(rd, segs, lo_v, hi_v)
    print("  候选 %d 个" % len(cand))
    if cand.size == 0:
        raise SystemExit("值域内没候选，换 --low/--high")
    if cand.size > 400000:
        print("  候选过多，随机抽 400000 个")
        cand = cand[np.random.choice(cand.size, 400000, replace=False)]

    print("\n=== 等 14 s 让旧 CD 归零 ===")
    time.sleep(14.0)

    print("\n=== 第 1 轮：按 act1 %d，连拍 %d 帧 ===" % (args.act, args.frames), flush=True)
    hp0 = hpv()
    M, TS = sample_series(rd, cand, args.frames, args.period, act=args.act)
    hp1 = hpv()
    print("  血条前 %s -> 后 %s" % (hp0, hp1))
    print("  采样时刻 %s" % np.round(TS, 2).tolist())

    # ---- 判据 ----
    d = np.diff(M, axis=0)                      # (n-1, k)
    noninc = (d <= 1e-4).all(axis=0)            # 单调不增
    span = M[0] - M[-1]
    start_ok = (M[0] >= args.cd - 5.0) & (M[0] <= args.cd + 1.0)
    span_ok = (span >= 3.0) & (span <= args.cd + 1.0)
    rate = span / max(TS[-1] - TS[0], 1e-3)
    rate_ok = (rate >= 0.35) & (rate <= 1.6)
    m = noninc & start_ok & span_ok & rate_ok
    print("\n  单调不增 %d / 起点合格 %d / 跨度合格 %d / 速率合格 %d -> 全过 %d"
          % (int(noninc.sum()), int((noninc & start_ok).sum()),
             int((noninc & start_ok & span_ok).sum()), int((noninc & rate_ok).sum()),
             int(m.sum())))

    idx = np.where(m)[0]
    rows = [(int(cand[i]), float(M[0, i]), float(M[-1, i])) for i in idx]
    rows.sort(key=lambda x: -x[1])
    print("\n=== 候选（首值 → 末值）===")
    for a, s0, s1 in rows[:args.top]:
        print("  0x%x  %.3f -> %.3f" % (a, s0, s1))

    payload = {"pid": pid, "act": args.act, "cd": args.cd, "ts": time.time(),
               "range": [lo_v, hi_v], "n_cand": int(cand.size),
               "series": [[float(M[j, i]) for j in range(M.shape[0])]
                          for i in idx[:40]],
               "cand": ["0x%x" % a for a, _s, _t in rows[:60]],
               "ts_frames": TS.tolist()}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)

    # ---- 第 2 轮复验（只对前 30 个）----
    if len(rows) > 0:
        top = np.array([a for a, _s, _t in rows[:30]], dtype=np.int64)
        print("\n=== 等 16 s 后复验前 %d 个 ===" % len(top))
        time.sleep(16.0)
        M2, TS2 = sample_series(rd, top, args.frames, args.period, act=args.act)
        d2 = np.diff(M2, axis=0)
        ok2 = (d2 <= 1e-4).all(axis=0) & ((M2[0] - M2[-1]) >= 3.0)
        print("  复现的：%d / %d" % (int(ok2.sum()), len(top)))
        for i in np.where(ok2)[0]:
            print("  ★ 0x%x  %.3f -> %.3f（复验 %.3f -> %.3f）"
                  % (top[i], rows[i][1], rows[i][2], M2[0, i], M2[-1, i]))

        if args.apply and ok2.any():
            k = int(np.where(ok2)[0][0])
            name = args.name or {10: "skill1", 11: "skill2", 12: "skill3",
                                 13: "sub", 15: "summon", 16: "scroll"}.get(
                args.act, "act%d" % args.act)
            try:
                with open(CACHE, "r", encoding="utf-8") as f:
                    cdj = json.load(f)
            except Exception:
                cdj = {}
            cdj.setdefault("map", {})[name] = {
                "addr": "0x%x" % int(top[k]), "cd": args.cd,
                "act": args.act, "weak": False}
            cdj["pid"] = pid
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(cdj, f, ensure_ascii=False, indent=1)
            print("已并入 %s -> %s  %#x" % (CACHE, name, int(top[k])))


if __name__ == "__main__":
    main()
