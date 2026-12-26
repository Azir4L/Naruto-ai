"""奥义点：加固版序列扫描（v28）—— 加入「降到 0 点」和「复位回满 + 静置」

为什么加这两步
  v27 找到 4 个严格 [3,2,1,0] 的槽，但事后复核立刻不稳：
      reset→orbs=4 时它们读出 0 / 1067227446 / 3 / 0（应当都是 3）
  说明它们要么是计时器，要么落在被回收复用的堆页里。
  一个真字段必须扛得住下面整条链。

采样链（每步都视觉确认，任一步不成立立刻中止）
  A  reset  → orbs=4
  B  sub    → orbs=3
  C  sub    → orbs=2
  D  sub    → orbs=1
  E  sub    → orbs=0
  F  reset  → orbs=4      ← 能与 A 对上，才排除「只降不升」的计时器
  G  静置 2 s 仍是 orbs=4  ← 能与 F 对上，才排除被回收复用的堆页

判定（任一成立即为强候选）
  S1  A,B,C,D,E == 4,3,2,1,0
  S2  A,B,C,D,E == 3,2,1,0,-1
  S3  A,B,C,D,E == 0,1,2,3,4
  S5  A,B,C,D,E == 15,14,12,8,0   或 15,7,3,1,0
  S4  逐级 ±1 单调链
并且要求 F == A、G == F。
"""
import json
import os
import sys
import time

import numpy as np

import fastshot as F
import nrt_state as S
import nrtnet
import orb_arena as OA
import orb_world2 as W
import panel as P
import relaunch as R

CD_SUB = 5.2
CHUNK_MB = 24
MIN_MB = 0.2
LO, HI = 1, 15
HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "orb_seq_all2.json")
NPZ = os.path.join(MODELS, "orb_seq_all2.npz")


def scan_superset(rd, segs):
    addrs, vals = [], []
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            n4 = (n // 4) * 4
            if n4 >= 4:
                d, bad = rd.read_block(lo + off, n4)
                m = (len(d) // 4) * 4
                if m >= 4:
                    a = np.frombuffer(d[:m], np.int32)
                    idx = np.where((a >= LO) & (a <= HI))[0]
                    if len(idx):
                        addrs.append((lo + off) + idx.astype(np.uint64) * np.uint64(4))
                        vals.append(a[idx].copy())
            off += n
    if not addrs:
        return np.zeros(0, np.uint64), np.zeros(0, np.int32)
    return np.concatenate(addrs), np.concatenate(vals)


def read_many(rd, addrs, chunk=480):
    out = np.zeros(len(addrs), np.int64)
    for i in range(0, len(addrs), chunk):
        part = [int(x) for x in addrs[i:i + chunk]]
        try:
            v = rd.read_u32(part)
        except Exception:
            try:
                v = [int(x) & 0xFFFFFFFF for x in rd.read_i32(part)]
            except Exception:
                v = [0] * len(part)
        arr = np.array([int(x) & 0xFFFFFFFF for x in v], dtype=np.uint32)
        out[i:i + len(arr)] = arr.view(np.int32).astype(np.int64)
    return out


def drop(act, want):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if F.state()["orbs"] < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.4)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    print("   降点 %d -> %d  tapped=%s confirmed=%s" % (before, n, got, ok))
    return ok and got


def step(rd, live, tag, want, act=None):
    """确认 orbs==want 后回读一批地址。"""
    if act is not None:
        if not drop(act, want):
            return None
        time.sleep(CD_SUB)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    if not ok:
        print("   !! %s 确认失败（实际 %d %s）" % (tag, n, OA.fmt(det)))
        return None
    t0 = time.time()
    v = read_many(rd, live)
    print("   [%s] orbs=%d 回读 %d 个 %.1fs" % (tag, n, len(v), time.time() - t0))
    if not OA.orbs_stable(want, tries=6, gap=0.16)[0]:
        print("   !! %s 读后状态变了，作废" % tag)
        return None
    return v


def main(mode="anon"):
    rd = W.setup()
    act = nrtnet.ActClient()
    pid = S._pid_int()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    if mode == "arena":
        _p, lo, ln = OA.arena()
        segs = [(lo, ln)]
    else:
        segs = [(lo, ln) for lo, ln in W.anon_segs(pid, max_mb=400)
                if ln >= MIN_MB * 1048576]
    print("[seq2] %d 段 / %.1f MB  超集 int32∈[%d,%d]"
          % (len(segs), sum(n for _, n in segs) / 1048576.0, LO, HI))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 起点不是 4 点，中止")
        return

    t0 = time.time()
    addrs, v4 = scan_superset(rd, segs)
    print("   超集 %d 个  %.1fs" % (len(v4), time.time() - t0))
    if not OA.orbs_stable(4, tries=6, gap=0.16)[0]:
        print("!! 扫描期间状态变了，作废")
        return

    live = addrs
    chain = {"A": v4}
    for tag, want in (("B", 3), ("C", 2), ("D", 1), ("E", 0)):
        v = step(rd, live, tag, want, act=act)
        if v is None:
            print("!! 链在 %s 断了" % tag)
            json.dump({"pid": pid, "broken_at": tag,
                       "have": list(chain)}, open(OUT, "w"), indent=1)
            return
        chain[tag] = v
        np.savez_compressed(NPZ, addrs=live, **{k: v for k, v in chain.items()})

    # F：复位回满
    R.tap(*P.HUD_RESET, wait=2.0)
    vf = step(rd, live, "F", 4)
    if vf is None:
        print("!! 复位后确认失败")
        return
    chain["F"] = vf
    # G：静置 2 s 再读
    time.sleep(2.0)
    vg = step(rd, live, "G", 4)
    if vg is None:
        print("!! 静置后确认失败")
        return
    chain["G"] = vg
    np.savez_compressed(NPZ, addrs=live, **{k: v for k, v in chain.items()})

    a, b, c, d, e = (chain["A"], chain["B"], chain["C"], chain["D"], chain["E"])
    f, g = chain["F"], chain["G"]

    print("\n=== 判定（并要求 F==A 且 G==F）===")
    res = {"pid": pid, "n": int(len(a)), "hits": {}, "samples": {}}

    def check(name, pat, extra=None):
        m = np.ones(len(a), bool)
        for arr, want in zip((a, b, c, d, e), pat):
            m &= (arr == want)
        if extra is not None:
            m = extra(m)
        idx = np.where(m)[0]
        print("  %-18s %d 个" % (name, len(idx)))
        rows = []
        for k in idx[:15]:
            rows.append({"addr": hex(int(live[k])),
                         "seq": [int(a[k]), int(b[k]), int(c[k]), int(d[k]), int(e[k])],
                         "FG": [int(f[k]), int(g[k])]})
            print("     0x%-14x %s  F/G=%s" % (int(live[k]), rows[-1]["seq"], rows[-1]["FG"]))
        res["hits"][name] = int(len(idx))
        if rows:
            res["samples"][name] = rows
        return idx

    fa = lambda m: m & (f == a) & (g == f)
    check("S1[4,3,2,1,0]", (4, 3, 2, 1, 0), fa)
    check("S2[3,2,1,0,-1]", (3, 2, 1, 0, -1), fa)
    check("S5a[15,14,12,8,0]", (15, 14, 12, 8, 0), fa)
    check("S5b[15,7,3,1,0]", (15, 7, 3, 1, 0), fa)
    e1, e2, e3, e4 = b - a, c - b, d - c, e - d
    mono = (np.abs(e1) == 1) & (e2 == e1) & (e3 == e1) & (e4 == e1)
    check("S4[±1 链]", None, lambda m: mono & (f == a) & (g == f))
    # 只要求 F==A 的宽口（便于人工看）
    check("S1 仅 A,B,F", (4, 3, 2, 1, 0), lambda m: (f == a))

    json.dump(res, open(OUT, "w"), indent=1)
    print("   -> %s\n   -> %s" % (OUT, NPZ))
    act.close()


if __name__ == "__main__":
    main("arena" if "--arena" in sys.argv else "anon")
