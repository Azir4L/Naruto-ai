"""CD 候选逐个定案（cd_scan.py 的差分命中表 → 这条逐帧曲线）。

判据（真 CD 唯一形态）：
  复位后 == 满 CD 秒数（或哨兵） → 按技能 → 立即开始**每秒 −1** 线性下降
  → 归零（或回哨兵）→ 冷却结束。

用法：
    py cd_verify.py --addr 0x780d70ad5b34,0x780d70ad5c34 --act 10 --secs 16
    py cd_verify.py --from-scan --act 10 --secs 16        # 自动取 models/cd_scan.json 的 diff 前 12 个
    py cd_verify.py --addr 0x... --act 10 --secs 16 --apply --name skill1
⚠ 跑之前停掉 dashboard。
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

SCAN = os.path.join(HERE, "..", "models", "cd_scan.json")
CACHE = os.path.join(HERE, "..", "models", "cd_field.json")
OUT = os.path.join(HERE, "..", "models", "cd_verify.json")


def fire(act):
    c = ActClient()
    c.send("act1 %d" % act)
    time.sleep(0.16)
    c.send("act1 8")


def poll(rd, addrs, n, period):
    rows, ts = [], []
    t0 = time.time()
    for i in range(n):
        rows.append(rd.read_f32(addrs))
        ts.append(time.time() - t0)
        el = time.time() - t0
        nxt = period * (i + 1)
        if nxt > el:
            time.sleep(nxt - el)
    return np.array(rows, dtype=np.float64), np.array(ts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default=None)
    ap.add_argument("--from-scan", action="store_true")
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--secs", type=float, default=16.0)
    ap.add_argument("--period", type=float, default=0.20)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    if args.from_scan:
        with open(SCAN, "r", encoding="utf-8") as f:
            sc = json.load(f)
        addrs = [int(a, 16) for a in sc["diff"][:args.limit]]
        print("取自 %s 的 diff 前 %d 个" % (SCAN, len(addrs)))
    else:
        addrs = [int(x, 16) for x in args.addr.split(",")]

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)

    print("pid %d  监控 %d 个地址" % (pid, len(addrs)))

    print("\n复位，等 2.5 s …")
    R.tap(*P.HUD_RESET)
    time.sleep(2.5)

    n = int(args.secs / args.period)
    pre, _t = poll(rd, addrs, 4, args.period)
    print("  按下前基线：%s" % np.round(pre[-1], 3).tolist())

    print("按 act1 %d，连拍 %.1f s（%.0f 拍）…" % (args.act, args.secs, n), flush=True)
    fire(args.act)
    M, TS = poll(rd, addrs, n, args.period)

    print("\n=== 曲线（每列一个地址，每 5 拍打一行）===")
    hdr = "  t     " + "".join("%-10s" % ("%x" % a)[-8:] for a in addrs)
    print(hdr)
    for i in range(0, n, 5):
        print("  %-5.2f " % TS[i] + "".join("%-10.2f" % M[i, j] for j in range(len(addrs))))

    # ---- 判定：每秒 −1 的线性下降 ----
    print("\n=== 判定 ===")
    res = []
    for j, a in enumerate(addrs):
        col = M[:, j]
        d = np.diff(col)
        neg = d[(d < -0.05)]
        if len(neg) < max(4, int(args.secs * 0.4)):
            print("  0x%x  下降拍数不足（%d）" % (a, len(neg)))
            continue
        rate = -(col[-1] - col[0]) / max(TS[-1] - TS[0], 1e-3)
        linear = float(np.std(np.abs(neg)) / max(abs(np.mean(neg)), 1e-6))
        start = col[0]
        end = col[-1]
        good = (0.6 <= rate <= 1.4) and linear < 0.9 and start > 1.0
        res.append((a, start, end, rate, linear, good))
        print("  0x%x  start=%.2f end=%.2f  速率=%.2f/s  线性离散=%.2f  %s"
              % (a, start, end, rate, linear, "★ CD" if good else ""))

    ok = [r for r in res if r[5]]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "act": args.act, "ts": time.time(),
                   "addrs": ["0x%x" % a for a in addrs],
                   "ts_frames": TS.tolist(),
                   "series": M.tolist(),
                   "verdict": [{"addr": "0x%x" % r[0], "start": r[1],
                                "end": r[2], "rate": r[3], "lin": r[4],
                                "ok": r[5]} for r in res]},
                  f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)

    if args.apply and ok:
        name = args.name or {10: "skill1", 11: "skill2", 12: "skill3",
                             13: "sub", 15: "summon", 16: "scroll"}.get(
            args.act, "act%d" % args.act)
        cdv = round(float(ok[0][1]), 1)
        try:
            with open(CACHE, "r", encoding="utf-8") as f:
                cdj = json.load(f)
        except Exception:
            cdj = {}
        cdj.setdefault("map", {})[name] = {"addr": "0x%x" % ok[0][0],
                                           "cd": cdv, "act": args.act,
                                           "weak": False}
        cdj["pid"] = pid
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(cdj, f, ensure_ascii=False, indent=1)
        print("已并入 %s -> %s  0x%x  CD=%.1f" % (CACHE, name, ok[0][0], cdv))


if __name__ == "__main__":
    main()
