"""CD 内存重定位（全 rw 段版，v2：哨兵地址表 + 按下后秒级批量读值）。

## 为什么要有 v2（2026-11-04 实测）
v1 的做法是「扫一遍 → 按技能 → 再扫一遍」，**第 2 遍全段扫描要 31 秒**，
而 skill1 的 CD 只有 12 秒 —— 等扫完 CD 早回 100 了，只能捞到 0.6~0.7 这种噪声。
`cd_mem.locate_one()` 的失败根因也是同类：判据写反（要求「按下后还是 100」）。

v2 流程：
  1. 全 rw 段分块扫 float32 == 100.0，把**所有哨兵地址**收进一个大 numpy 数组；
  2. 按技能（act1 N），0.30 s 后按 still；
  3. 立刻（< 2 s 内）用 `read_f32` 分批读这几十万个哨兵的当前值；
  4. 候选 = 现在 != 100.0 且落在 (0.3, cd + 1.5]；
  5. 再等 1.2 s 复读一次，留「严格单调递减」的（真 CD 是每秒 −1，别的东西不会这么走）。

## 用法
    py cd_reloc.py --act 10 --cd 12 --min-mb 4
    py cd_reloc.py --act 11 --cd 10 --min-mb 4
    py cd_reloc.py --act 12 --cd 12
    py cd_reloc.py --act 16 --cd 15
    py cd_reloc.py --act 15 --cd 20
    py cd_reloc.py --act 13 --cd 5
加 `--apply --name skill2` 命中后并入 models/cd_field.json。

⚠ 跑之前必须停掉 dashboard：设备侧 nrtread 串行 accept，第二条连接会等到超时。
⚠ 「复位」用短按 `R.tap(*P.HUD_RESET)`，长按会整局重开把对象全重建。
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
OUT = os.path.join(HERE, "..", "models", "cd_reloc.json")
READY = np.float32(100.0)
MAXB = 256 * 1024
BATCH = 500          # read_f32 单批地址数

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
        perm = p[1]
        if "r" not in perm or "w" not in perm:
            continue
        name = p[5] if len(p) > 5 else ""
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        out.append((lo, hi - lo, name))
    return out


def pick_segments(pid, min_mb=1.0, max_mb=600.0):
    segs = []
    for lo, ln, name in maps(pid):
        mb = ln / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        if name.startswith("[") or name.endswith(SKIP_SUFFIX):
            continue
        segs.append((lo, ln, name))
    segs.sort(key=lambda s: -s[1])
    return segs


def collect_sentinels(rd, segs, want=READY):
    """全段扫一遍，返回哨兵绝对地址的 numpy 数组（uint64）。"""
    addrs = []
    total = sum(s[1] for s in segs)
    done = 0
    t0 = time.time()
    for i, (lo, ln, name) in enumerate(segs):
        raw, bad = rd.read_block(lo, ln, chunk=MAXB)
        a = np.frombuffer(raw[:len(raw) // 4 * 4], dtype="<f4")
        idx = np.where(a == want)[0].astype(np.int64)
        if idx.size:
            addrs.append(lo + idx * 4)
        done += ln
        print("  [%2d/%d] %#x %6.1f MB  +%-6d 累计 %5.1f/%5.1f MB %.1fs%s"
              % (i + 1, len(segs), lo, ln / 1048576.0, idx.size,
                 done / 1048576.0, total / 1048576.0, time.time() - t0,
                 ("  bad=%d" % bad) if bad else ""), flush=True)
    return np.concatenate(addrs) if addrs else np.zeros(0, dtype=np.int64)


def read_many(rd, addrs):
    out = np.empty(len(addrs), dtype=np.float32)
    for i in range(0, len(addrs), BATCH):
        chunk = addrs[i:i + BATCH].tolist()
        vals = rd.read_f32(chunk)
        out[i:i + len(chunk)] = np.array(vals, dtype=np.float32)
    return out


def fire(act_idx):
    c = ActClient()
    c.send("act1 %d" % act_idx)
    time.sleep(0.20)
    c.send("act1 8")


def hp():
    try:
        import htable as HT
        return HT.read_pair()
    except Exception as e:
        return "(%s)" % e


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--cd", type=float, default=12.0)
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--max-mb", type=float, default=600.0)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--name", default=None)
    ap.add_argument("--no-reset", action="store_true")
    args = ap.parse_args()

    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先 py arena.py 恢复 daemon + forward）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)

    segs = pick_segments(pid, args.min_mb, args.max_mb)
    print("pid %d  %d 段  合计 %.1f MB" %
          (pid, len(segs), sum(s[1] for s in segs) / 1048576.0))

    if not args.no_reset:
        print("\n短按复位 …")
        R.tap(*P.HUD_RESET)
        time.sleep(1.8)

    print("\n=== 扫哨兵（float32 == 100.0，全 rw 段）===")
    sent = collect_sentinels(rd, segs)
    print("  哨兵合计 %d 个" % len(sent))
    if sent.size == 0:
        raise SystemExit("没有 100.0 哨兵，窗口/进程不对")

    v0 = read_many(rd, sent)
    print("  基线复读：仍 ==100 的 %d / %d" % (int((v0 == READY).sum()), len(sent)))

    print("\n=== 按下 act1 %d ===" % args.act, flush=True)
    print("  血条前 %s" % (hp(),))
    fire(args.act)
    t_fire = time.time()

    v1 = read_many(rd, sent)
    dt1 = time.time() - t_fire
    print("  第 1 次复读 %.2fs 后：血条 %s" % (dt1, hp()))

    time.sleep(1.2)
    v2 = read_many(rd, sent)
    dt2 = time.time() - t_fire
    print("  第 2 次复读 %.2fs 后：血条 %s" % (dt2, hp()))

    # ---- 筛选 ----
    up = args.cd + 1.5 if args.cd > 0 else 99.5
    m1 = (v0 == READY) & (v1 != READY) & (v1 > 0.30) & (v1 <= up)
    print("\n  按下后离开 100 且落在 (0.30, %.1f] 的：%d" % (up, int(m1.sum())))

    m2 = m1 & (v2 < v1) & (v2 >= 0)           # 严格递减（真 CD 每拍 −1）
    print("  且 1.2s 后严格递减的：%d" % int(m2.sum()))

    idx = np.where(m2)[0]
    rows = [(int(sent[i]), float(v1[i]), float(v2[i])) for i in idx]
    rows.sort(key=lambda x: -x[1])
    print("\n=== 候选（按第 1 次读数降序，理论应接近 %s）===" % args.cd)
    for a, x, y in rows[:args.top]:
        print("  0x%x  %.3f -> %.3f  (Δ%.3f)" % (a, x, y, x - y))

    payload = {"pid": pid, "act": args.act, "cd": args.cd, "ts": time.time(),
               "n_sentinel": int(len(sent)),
               "cand": ["0x%x" % a for a, _x, _y in rows[:60]],
               "vals": [[float(x), float(y)] for _a, x, y in rows[:60]]}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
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
        cdj.setdefault("map", {})[name] = {
            "addr": "0x%x" % rows[0][0], "cd": args.cd,
            "act": args.act, "weak": True}
        cdj["pid"] = pid
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(cdj, f, ensure_ascii=False, indent=1)
        print("已并入 %s -> %s  %#x" % (CACHE, name, rows[0][0]))


if __name__ == "__main__":
    main()
