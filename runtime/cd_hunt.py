"""CD 内存定位 v3：贴着 fighter/血量窗扫，按下技能后**立刻**取一次值域，再隔秒复读。

为什么之前两版都空手（2026-11-04）：
- v1「扫→按→扫」：第二遍全段 31 s > skill1 CD 12 s。
- v2「先收集全部 100.0 哨兵再批量读」：93 万个哨兵里按下后只有 45 个离开 100.0，
  没有一个落在 12.0 档 → **本版本 CD 字段不是从 100.0 起跳的**（早前「就绪=100 哨兵」
  只在旧 pid 那局对某个技能成立）。

v3 做法（每轮 3~5 s，稳在 CD 窗口内）：
  1. 窗 = fighter 表所在段 ±margin（`cd_mem.window`，实测 272 MB，读一遍约 4 s）；
  2. `R.tap(HUD_RESET)` 复位让所有技能就绪，等 2 s；
  3. 按 `act1 N` → 0.6 s 后第一次整窗读，取 float32 ∈ [cd-4.5, cd+1.0] 的候选；
  4. 候选通常只有几千个 → 立刻 `read_f32` 批量读，记 t0；
  5. 隔 2.0 s 再读一次；留「严格递减且降幅 1.0~3.5」的；
  6. 再隔 2.0 s 第三次确认，留继续降的 → 真 CD 每秒 −1，别的东西不会这么走。

用法：py cd_hunt.py --act 10 --cd 12 --apply --name skill1
⚠ 跑之前停掉 dashboard（设备侧串行 accept）。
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
OUT = os.path.join(HERE, "..", "models", "cd_hunt.json")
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
    time.sleep(0.18)
    c.send("act1 8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--margin-mb", type=float, default=8.0)
    ap.add_argument("--lo", type=float, default=None)
    ap.add_argument("--hi", type=float, default=None)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    lo_v = args.lo if args.lo is not None else max(0.0, args.cd - 4.5)
    hi_v = args.hi if args.hi is not None else args.cd + 1.0

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)

    lo, ln = cd_mem.window(pid, args.margin_mb)
    print("pid %d  窗 %#x  %.1f MB  值域 [%.2f, %.2f]"
          % (pid, lo, ln / 1048576.0, lo_v, hi_v))

    print("复位 …")
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)

    print("\n按 act1 %d，0.6 s 后整窗扫值域 …" % args.act, flush=True)
    fire(args.act)
    t_fire = time.time()
    time.sleep(0.35)
    raw, bad = rd.read_block(lo, ln, chunk=MAXB)
    a = np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4")
    idx = np.where((a >= np.float32(lo_v)) & (a <= np.float32(hi_v)))[0].astype(np.int64)
    cand = lo + idx * 4
    print("  扫完 %.2fs（bad=%d）  候选 %d 个" % (time.time() - t_fire, bad, cand.size))
    if cand.size == 0:
        raise SystemExit("值域内无候选，换 --lo/--hi")
    if cand.size > 300000:
        cand = cand[np.random.choice(cand.size, 300000, replace=False)]
        print("  抽稀到 %d" % cand.size)

    v1 = read_many(rd, cand)
    t1 = time.time() - t_fire
    time.sleep(2.0)
    v2 = read_many(rd, cand)
    t2 = time.time() - t_fire
    time.sleep(2.0)
    v3 = read_many(rd, cand)
    t3 = time.time() - t_fire
    print("  三次读数 t=%.1f/%.1f/%.1f s" % (t1, t2, t3))

    m = ((v2 < v1 - 0.4) & (v2 > v1 - 4.0) &
         (v3 < v2 - 0.4) & (v3 > v2 - 4.0) & (v2 > 0.05) & (v3 >= 0))
    print("  严格递减三段：%d" % int(m.sum()))
    j = np.where(m)[0]
    rows = sorted([(int(cand[i]), float(v1[i]), float(v2[i]), float(v3[i])) for i in j],
                  key=lambda x: -x[1])
    for a0, x1, x2, x3 in rows[:20]:
        print("  0x%x  %.3f -> %.3f -> %.3f" % (a0, x1, x2, x3))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "act": args.act, "cd": args.cd, "ts": time.time(),
                   "n_cand": int(cand.size),
                   "cand": ["0x%x" % r[0] for r in rows[:60]],
                   "vals": [[r[1], r[2], r[3]] for r in rows[:60]]},
                  f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)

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
