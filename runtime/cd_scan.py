"""CD 内存定位 v4：整窗「按下前后差分」+ 三点衰减确认。

## 为什么前三版都空手（2026-11-04 全部实测）
- v1 `cd_mem.locate_one`：判据写反（要求「按下后还是 100」），且窗口只覆盖血量段。
- v2 `cd_reloc.py`「扫→按→扫」：第二遍全段 31 s > skill1 CD 12 s。
- v3 `cd_hunt.py`「按→扫值域→三段复读」：扫描 7 s 才结束，第一拍已经 t=7，
  落在 [cd-4.5, cd+1] = [7.5, 13] 的值域时 CD 早跑掉，且 93 万个 100.0 哨兵里
  按下后只有 45 个离开 100.0 —— **本版本 CD 不从 100.0 起跳**，「就绪=100 哨兵」
  这条只对旧 pid 那局成立。

## v4：不猜「就绪值」，只看「按下前后谁在掉」
  1. 复位（所有技能就绪），等 2 s；
  2. 整窗读一遍 → 数组 A（272 MB，约 7 s）；
  3. 立刻按 `act1 N` → 等 0.30 s → 整窗再读一遍 → 数组 B（约 7 s，此刻 CD 已过 ~7 s）；
  4. 差分：`A - B ∈ (3.0, cd + 2.0)` 且 `B ∈ (0.02, cd)` —— 真 CD 唯一会「一次掉好几秒」；
  5. 把候选读到内存，**再隔 2 s / 4 s 各读一次**，留严格递减的（别的东西不会这么走）；
  6. 打印前 20 名，写 `models/cd_scan.json`，`--apply` 并入 `cd_field.json`。

用法：`py cd_scan.py --act 10 --cd 12 --apply --name skill1`
⚠ 跑之前停掉 dashboard（设备侧 nrtread 串行 accept，第二条连接会等到超时）。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import cd_mem
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

CACHE = os.path.join(HERE, "..", "models", "cd_field.json")
OUT = os.path.join(HERE, "..", "models", "cd_scan.json")
MAXB = 256 * 1024
BATCH = 400


def read_many(rd, addrs):
    out = np.empty(len(addrs), dtype=np.float32)
    for i in range(0, len(addrs), BATCH):
        chunk = addrs[i:i + BATCH].tolist()
        out[i:i + len(chunk)] = np.array(rd.read_f32(chunk), dtype=np.float32)
    return out


def fire(act):
    c = ActClient()
    c.send("act1 %d" % act)
    time.sleep(0.16)
    c.send("act1 8")


def readwin(rd, lo, ln):
    raw, bad = rd.read_block(lo, ln, chunk=MAXB)
    m = len(raw) // 4 * 4
    return np.frombuffer(raw[:m], dtype="<f4"), bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--margin-mb", type=float, default=8.0)
    ap.add_argument("--drop", type=float, default=3.0, help="最少掉多少秒才算 CD")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)

    lo, ln = cd_mem.window(pid, args.margin_mb)
    n = ln // 4
    print("pid %d  窗 %#x  %.1f MB  %d 个 float" % (pid, lo, ln / 1048576.0, n))

    print("复位 …")
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)

    print("\n[1/3] 按下前整窗快照 …", flush=True)
    t0 = time.time()
    A, bad1 = readwin(rd, lo, ln)
    print("      %.1fs  bad=%d" % (time.time() - t0, bad1))

    print("[2/3] 按 act1 %d，再整窗快照 …" % args.act, flush=True)
    t1 = time.time()
    fire(args.act)
    time.sleep(0.30)
    B, bad2 = readwin(rd, lo, ln)
    print("      %.1fs  bad=%d" % (time.time() - t1, bad2))

    m = min(len(A), len(B))
    while m % 4:
        m -= 1
    A = A[:m]
    B = B[:m]
    drop = A - B
    ok = ((drop >= np.float32(args.drop)) & (drop <= np.float32(args.cd + 2.0)) &
          (B > np.float32(0.02)) & (B <= np.float32(args.cd + 0.6)) &
          np.isfinite(A) & np.isfinite(B))
    idx = np.where(ok)[0].astype(np.int64)
    print("\n      差分命中 %d 个（掉 %.0f~%.0f 秒且落在 (0.02, %.1f]）"
          % (idx.size, args.drop, args.cd + 2.0, args.cd + 0.6))
    if idx.size == 0:
        raise SystemExit("没有差分命中：CD 可能不走 float32，或在窗外的段")
    if idx.size > 200000:
        keep = np.argsort(-drop[idx])[:200000]
        idx = idx[keep]
        print("      抽稀到 %d（按掉幅降序）" % idx.size)

    cand = lo + idx * 4
    print("\n[3/3] 候选三点复读（含「回 100 哨兵」的情况）…", flush=True)
    v_now = read_many(rd, cand)
    time.sleep(1.6)
    v_2 = read_many(rd, cand)
    time.sleep(1.6)
    v_4 = read_many(rd, cand)

    # 真 CD 的两种合法形态：
    #   a) 还在走：v_now > v_2 > v_4，每段降 1.0~3.0
    #   b) 已走完：v_4 跳回哨兵（>=50）或归零，v_now > v_2
    still = (v_2 < v_now - 0.5) & (v_4 <= v_2)
    back = (v_2 < v_now - 0.5) & ((v_4 >= 50.0) | (v_4 <= 0.02))
    dec = still | back
    print("      继续递减 %d / 已回哨兵 %d -> 合计 %d"
          % (int(still.sum()), int(back.sum()), int(dec.sum())))

    rows = []
    for i in np.where(dec)[0]:
        rows.append((int(cand[i]), float(v_now[i]), float(v_2[i]), float(v_4[i])))
    rows.sort(key=lambda x: -x[1])
    print("\n=== 候选（现 → +1.6s → +3.2s）===")
    for a, x, y, z in rows[:args.top]:
        print("  0x%x  %.3f -> %.3f -> %.3f" % (a, x, y, z))

    # 无论三点是否过关，都把 304 个差分命中全存下来，供 cd_verify.py 慢速复核
    allrows = sorted([(int(cand[i]), float(A[idx[i]]), float(B[idx[i]]))
                      for i in range(len(idx))], key=lambda x: -x[2])

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "act": args.act, "cd": args.cd, "ts": time.time(),
                   "n_diff": int(idx.size),
                   "cand": ["0x%x" % r[0] for r in rows[:80]],
                   "vals": [[r[1], r[2], r[3]] for r in rows[:80]],
                   "diff": ["0x%x" % r[0] for r in allrows[:400]],
                   "diff_vals": [[r[1], r[2]] for r in allrows[:400]]},
                  f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)
    print("   差分命中地址表（前 40，A 按前 → B 按后）:")
    for a, x, y in allrows[:40]:
        print("     0x%x  %.3f -> %.3f  (掉 %.2f)" % (a, x, y, x - y))

    if args.apply and rows:
        name = args.name or {10: "skill1", 11: "skill2", 12: "skill3",
                             13: "sub", 15: "summon", 16: "scroll"}.get(
            args.act, "act%d" % args.act)
        try:
            with open(CACHE, "r", encoding="utf-8") as f:
                cdj = json.load(f)
        except Exception:
            cdj = {}
        cdj.setdefault("map", {})[name] = {"addr": "0x%x" % rows[0][0],
                                           "cd": args.cd, "act": args.act,
                                           "weak": False}
        cdj["pid"] = pid
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(cdj, f, ensure_ascii=False, indent=1)
        print("已并入 %s -> %s  %#x" % (CACHE, name, rows[0][0]))


if __name__ == "__main__":
    main()
