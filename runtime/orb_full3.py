#!/usr/bin/env python
"""
orb_full3.py —— 全 rw 段三趟定值扫描（奥义点定位，v3 带状态护栏）

背景
----
v1 在 fighter 所在的 153 MB Lua 段里用 `int32 4 -> 3 -> 4` 精确匹配 → 0 个。
说明奥义点不是「剩余点数」的裸 int32。可能表示：

  A. 「已消耗点数」计数器：0 -> 1 -> 0
  B. 位掩码（4 颗灯）：0b1111=15 -> 0b0111=7 -> 15
  C. 浮点：f32/f64 的 4.0 -> 3.0

v3 用**值集合 + 三趟定值**一次覆盖全部：

    A 趟：全 rw 段收集 `int32 ∈ {3,4,7,15}` 或 `f32 ∈ {3.0,4.0}` 的槽
    B 趟：只保留「值变了」且新值 ∈ {0..7,15} 的
    C 趟：只保留「值回到 A」且「与 B 不同」的

v3 的关键修复（v2 死在这三处）
------------------------------
1. **状态护栏**：每个阶段开始前校验 `hp_self > 0.3` 且亮点数正确；不满足就
   `reset_and_heal()` 重来，失败 3 次直接退出（不再在「玩家已死、血条 0」的
   垃圾状态上采样 —— v2 就是这么得到 `[B] 奥义点 0` 然后全灭的）。
2. **替身窗口有界**：`sub_to_3()` 最多 3.0 s / 24 次点击，每 2 次查一次亮点数，
   并且每次循环都检查 `hp_self`，低于 0.25 立刻关「敌人攻击」并复位。
3. **亮点数必须恰好等于目标**（4→3 只接受「亮 3 个」，不接受「0 个」）。

用法
----
    py orb_full3.py
    py orb_full3.py --max-seg-mb 200 --top 50
    py orb_full3.py --resume         # 复用 .cap/orb_A.npz 的 A 趟候选
"""
import argparse
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import nrt_state as S
import nrtnet
import panel as P
import relaunch as R

CHUNK = 256 * 1024
CACHE = os.path.join(HERE, "..", ".cap", "orb_A.npz")
CACHE_ARENA = os.path.join(HERE, "..", ".cap", "orb_A_arena.npz")
DOT_ON = 0.15
DOT_DEAD = 0.05

INT_A = (3, 4, 7, 15)
F32_A = (3.0, 4.0)
INT_OK = (0, 1, 2, 3, 4, 5, 6, 7, 15)
F32_OK = (0.0, 1.0, 2.0, 3.0, 4.0)


def f32bits(v):
    return struct.unpack("<i", struct.pack("<f", v))[0]


A_BITS = np.array(sorted(set(INT_A) | {f32bits(v) for v in F32_A}), dtype=np.int32)
B_BITS = np.array(sorted(set(INT_OK) | {f32bits(v) for v in F32_OK}), dtype=np.int32)
F32_BITS = {f32bits(v) for v in (F32_A + F32_OK)}


def fmt(bits):
    if bits in F32_BITS:
        return "f32=%.3g" % struct.unpack("<f", struct.pack("<i", bits))[0]
    return "i32=%d" % bits


def dots():
    return F.state()["orbs_detail"]


def nlit():
    return sum(1 for v in dots() if v > DOT_ON)


def hp_self():
    return F.state()["hp_self"]


def reset_and_heal(act, tries=6):
    for _ in range(tries):
        R.tap(*P.HUD_RESET, wait=1.2)
        h = hp_self()
        if h > 0.6:
            return True
        time.sleep(0.6)
    return hp_self() > 0.3


def hit_to_4(act, max_wait=14.0):
    """把奥义点打回 4（命中 +1，最多 4）。"""
    t0 = time.time()
    while time.time() - t0 < max_wait:
        if nlit() >= 4 and hp_self() > 0.2:
            return True
        if hp_self() < 0.2:
            reset_and_heal(act)
            continue
        P.summon_enemy()
        act.send("tap 1")
        time.sleep(0.95)
    return nlit() >= 4


def sub_to_3(act, max_wait=3.2, max_taps=24):
    """受击 → 点替身，4→3。有界，且随时守着血量。"""
    if hp_self() < 0.3 and not reset_and_heal(act):
        return False
    P.set_switch(P.SW_ENEMY_ATK, True)
    t0 = time.time()
    taps = 0
    try:
        while time.time() - t0 < max_wait and taps < max_taps:
            act.send("tap 4")
            taps += 1
            time.sleep(0.06)
            if taps % 2 == 0:
                d = dots()
                lit = sum(1 for v in d if v > DOT_ON)
                dead = sum(1 for v in d if v < DOT_DEAD)
                if lit == 3 and dead == 1:
                    return True
                if lit == 0:            # HUD 消失 / 死亡
                    return False
                if hp_self() < 0.25:
                    return False
        return False
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)


def rw_segments(pid):
    out = R.su("cat /proc/%d/maps" % pid).stdout
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or not p[1].startswith("rw"):
            continue
        lo, hi = [int(x, 16) for x in p[0].split("-")]
        if hi > lo:
            rows.append((lo, hi))
    rows.sort()
    return rows


def read_seg(lo, hi, rd):
    n = hi - lo
    buf = bytearray(n)
    off = 0
    while off < n:
        k = min(CHUNK, n - off)
        try:
            b, bad = rd.read_block(lo + off, k)
        except Exception:
            b = b""
        if b:
            buf[off:off + len(b)] = b
        off += k
    return bytes(buf)


def read_bits(lo, idx, rd):
    """读 idx（单位=4 字节）处的 int32 位型。用 read_u32 避免符号/越界问题。"""
    out = np.zeros(len(idx), dtype=np.uint32)
    addrs = [lo + int(i) * 4 for i in idx]
    step = 400
    for k in range(0, len(addrs), step):
        part = addrs[k:k + step]
        try:
            vals = rd.read_u32(part)
        except Exception:
            vals = [0] * len(part)
        arr = np.array([int(v) & 0xFFFFFFFF for v in vals], dtype=np.uint64)
        out[k:k + len(part)] = arr.astype(np.uint32)
    return out.view(np.int32)


def do_pass_a(segs, rd, throttle=0.0):
    store = []
    n0 = 0
    t0 = time.time()
    for lo, hi in segs:
        buf = read_seg(lo, hi, rd)
        a32 = np.frombuffer(buf, dtype=np.int32)
        idx = np.nonzero(np.isin(a32, A_BITS))[0].astype(np.int64)
        if len(idx):
            store.append((lo, hi, idx, a32[idx].copy()))
            n0 += len(idx)
        if throttle:
            time.sleep(throttle)
    return store, n0, time.time() - t0


def save_a(store):
    los, his, idxs, vals = [], [], [], []
    for lo, hi, idx, va in store:
        los.append(lo); his.append(hi); idxs.append(idx); vals.append(va)
    np.savez_compressed(CACHE,
                        los=np.array(los, np.int64), his=np.array(his, np.int64),
                        idx=np.concatenate(idxs) if idxs else np.array([], np.int64),
                        val=np.concatenate(vals) if vals else np.array([], np.int32),
                        splits=np.cumsum([len(x) for x in idxs]))


def load_a():
    z = np.load(CACHE)
    los, his, idx, val, splits = z["los"], z["his"], z["idx"], z["val"], z["splits"]
    store = []
    prev = 0
    for k, sp in enumerate(splits):
        store.append((int(los[k]), int(his[k]),
                      idx[prev:sp].astype(np.int64), val[prev:sp].astype(np.int32)))
        prev = sp
    return store


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-seg-mb", type=int, default=0)
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--throttle", type=float, default=0.0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--arena-only", action="store_true",
                    help="只扫 fighter 表所在的那个 rw 段（约 150 MB，2 s/趟）")
    args = ap.parse_args()

    st = S.read(validate=False, with_orbs=False)
    if not st:
        print("!! 读不到状态")
        return 1
    pid = int(st["pid"])
    kb = int(st["self"]["addr"], 16) - 0x18
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return 1
    print("pid %s   self base 0x%x   hp %.3f/%.3f   点 %d %s" % (
        pid, kb, st["self"]["ratio"], st["opp"]["ratio"], nlit(), dots()), flush=True)

    act = nrtnet.ActClient()
    try:
        # ---------- A ----------
        if args.resume and os.path.exists(CACHE):
            store = load_a()
            print("[A] 复用缓存 %s（%d 段）" % (CACHE, len(store)), flush=True)
        else:
            if not reset_and_heal(act) or not hit_to_4(act):
                print("!! 状态不健康，无法开始")
                return 1
            print("[A] 奥义点 %d %s" % (nlit(), dots()), flush=True)
            segs = rw_segments(pid)
            if args.arena_only:
                segs = [(l, h) for l, h in segs if l <= kb < h]
                if not segs:
                    print("!! 找不到 fighter 段")
                    return 1
            if args.max_seg_mb:
                segs = [(l, h) for l, h in segs if (h - l) <= args.max_seg_mb * 1024 * 1024]
            print("    rw 段 %d 个 / %.1f MB" % (
                len(segs), sum(h - l for l, h in segs) / 1048576.0), flush=True)
            store, n0, dt = do_pass_a(segs, rd, args.throttle)
            print("    候选 %d 个   %.1f s" % (n0, dt), flush=True)
            try:
                save_a(store)
                print("    已缓存到 %s" % CACHE)
            except Exception as e:
                print("    缓存失败：%s" % e)

        # ---------- B ----------
        if not sub_to_3(act):
            print("!! 替身未能把点打到 3（当前 %d %s）" % (nlit(), dots()))
            return 1
        time.sleep(0.45)
        print("[B] 奥义点 %d %s" % (nlit(), dots()), flush=True)
        t0 = time.time()
        kept = []
        nb = 0
        for lo, hi, idx, va in store:
            vb = read_bits(lo, idx, rd)
            ch = (vb != va) & np.isin(vb, B_BITS)
            if ch.any():
                kept.append((lo, hi, idx[ch], va[ch], vb[ch]))
                nb += int(ch.sum())
        print("    变了且合法 %d 个   %.1f s" % (nb, time.time() - t0), flush=True)
        if nb == 0:
            print("!! B 趟为 0，判据需要再放宽")
            return 1

        # ---------- C ----------
        if not hit_to_4(act):
            print("!! 打不回 4（当前 %d %s）" % (nlit(), dots()))
            return 1
        time.sleep(0.6)
        print("[C] 奥义点 %d %s" % (nlit(), dots()), flush=True)
        t0 = time.time()
        final = []
        for lo, hi, idx, va, vb in kept:
            vc = read_bits(lo, idx, rd)
            back = (vc == va) & (vc != vb)
            for k in np.nonzero(back)[0]:
                final.append((lo + int(idx[k]) * 4, int(va[k]), int(vb[k])))
        print("    回到 A 的 %d 个   %.1f s" % (len(final), time.time() - t0), flush=True)

        print("\n=== 最终候选 ===", flush=True)
        for addr, va, vb in final[:args.top]:
            print("   ★ 0x%x   %s -> %s -> %s   (self base %+d)" % (
                addr, fmt(va), fmt(vb), fmt(va), addr - kb))
        if len(final) > args.top:
            print("   … 还有 %d 个" % (len(final) - args.top))
        return 0
    finally:
        act.close()


if __name__ == "__main__":
    sys.exit(main())
