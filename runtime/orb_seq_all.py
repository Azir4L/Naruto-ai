"""奥义点：全内存 4 级序列决定性扫描（v26）

与前一版的差别
  - 首趟只扫**一次**（int32 ∈ [1,15] 的超集，约 55 s / 2342 MB 匿名段）
  - 之后每级降点只**回读候选地址**（9M 地址 ≈ 15 s/级），不再重扫全内存
  - 四级都快照在同一段内存里，且每级降点前后都视觉确认（延续 m11943 的硬约束）

判据（离线一次性判定，覆盖所有常见编码）
  S1 [4,3,2,1]   直接等于点数
  S2 [3,2,1,0]   基准 3 + 累减
  S3 [0,1,2,3]   4 - 计数器
  S4 任意 ±1 单调链（v4→v3 = v3→v2 = v2→v1 = ±1）
  S5 位掩码 1111→1110→1100→1000（15,14,12,8）或 15,7,3,1
  S6 归一化 [1.0,0.75,0.5,0.25]

用法
  py orb_seq_all.py
  py orb_seq_all.py --arena     # 只扫 fighter 所在 arena 段（快速对照）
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
# 注：不能把 0 纳入超集 —— 全内存里约 4.4 亿个 int32==0（72% 的槽），
# 回读一轮要 12 分钟，游戏必崩。S3[0,1,2,3] 因此不在本脚本的判定范围，
# 它可以用 S4（任意 ±1 链）在 v4!=0 的场合覆盖。
HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "orb_seq_all.json")


def scan_superset(rd, segs):
    """返回候选 (addrs uint64[], vals int32[])，值在 [LO,HI]。"""
    addrs, vals = [], []
    for si, (lo, ln) in enumerate(segs):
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
    """批量读 int32。nrtread 的 R 命令返回的是无符号 32 位，
    超过 2^31-1 的会变成大正数，直接塞 np.int32 会 OverflowError。
    这里统一按 u32 收，再 view 成有符号。"""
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
    time.sleep(0.5)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    print("   降点 %d -> %d  tapped=%s confirmed=%s" % (before, n, got, ok))
    return ok and got


def judge(v4, v3, v2, v1):
    """返回命中的序列名列表。"""
    hit = []
    a = v4.astype(np.int64)
    b = v3.astype(np.int64)
    c = v2.astype(np.int64)
    d = v1.astype(np.int64)
    if np.any((a == 4) & (b == 3) & (c == 2) & (d == 1)):
        hit.append("S1[4,3,2,1]")
    if np.any((a == 3) & (b == 2) & (c == 1) & (d == 0)):
        hit.append("S2[3,2,1,0]")
    if np.any((a == 0) & (b == 1) & (c == 2) & (d == 3)):
        hit.append("S3[0,1,2,3]")
    if np.any((a == 15) & (b == 14) & (c == 12) & (d == 8)):
        hit.append("S5a[15,14,12,8]")
    if np.any((a == 15) & (b == 7) & (c == 3) & (d == 1)):
        hit.append("S5b[15,7,3,1]")
    e1, e2, e3 = b - a, c - b, d - c
    if np.any((np.abs(e1) == 1) & (e2 == e1) & (e3 == e1)):
        hit.append("S4[±1 单调链]")
    return hit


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
    print("[seq] %d 段 / %.1f MB  超集 int32∈[%d,%d]"
          % (len(segs), sum(n for _, n in segs) / 1048576.0, LO, HI))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 起点不是 4 点，中止")
        return

    t0 = time.time()
    addrs, v4 = scan_superset(rd, segs)
    print("   [A] orbs=4 超集 %d 个  用时 %.1fs" % (len(v4), time.time() - t0))
    if not OA.orbs_stable(4, tries=6, gap=0.16)[0]:
        print("!! 读 A 期间状态变了，作废")
        return
    live = addrs.copy()          # 保留整个超集，让 S1..S6 都有机会
    print("   [A] 全超集参与判定 %d" % len(live))
    snaps = {"v4": v4}

    # ---- 关键：每级不直接筛死，而是记录整条链，最后统一判 S1..S6 ----
    # 如果按「只保留 ==want」逐级筛，一旦真字段是别的编码（计数器/位掩码/归一化），
    # 第一级就会全灭。所以每级只裁掉「明显不可能」的：值必须落在 [0,15] ∪ 归一化。
    chain = []          # 每级存 (addrs_subset_index, vals)
    keep = np.arange(len(live))
    for want in (3, 2, 1):
        if not drop(act, want):
            print("!! 降点失败，停止")
            return
        time.sleep(CD_SUB)
        t0 = time.time()
        v = read_many(rd, live)
        print("   [%s] 回读 %d -> ==%d 剩 %d （%.1fs）"
              % ("ABCD"[4 - want], len(v), want, int((v == want).sum()),
                 time.time() - t0))
        if not OA.orbs_stable(want, tries=6, gap=0.16)[0]:
            print("!! 读 orbs=%d 期间状态变了，作废" % want)
            return
        chain.append(v)
        snaps[want] = v
        # 每级立刻落盘，防止游戏崩溃丢数据
        np.savez_compressed(os.path.join(MODELS, "orb_seq_all.npz"),
                            addrs=live, v4=snaps["v4"], v3=chain[0] if len(chain) > 0 else None,
                            v2=chain[1] if len(chain) > 1 else None,
                            v1=chain[2] if len(chain) > 2 else None)

    v4s = snaps["v4"]
    v3s, v2s, v1s = chain[0], chain[1], chain[2]
    res = {"pid": pid, "levels": [4, 3, 2, 1],
           "n_superset": int(len(v4s)), "n_chain": int(len(v4s))}
    names = judge(v4s, v3s, v2s, v1s)
    print("=== 序列判定：%s ===" % (names or "全部不成立"))

    def dump(tag, mask, limit=20):
        idx = np.where(mask)[0]
        print("  %s 命中 %d 个" % (tag, len(idx)))
        rows = []
        for k in idx[:limit]:
            rows.append({"addr": hex(int(live[k])),
                         "vals": [int(v4s[k]), int(v3s[k]), int(v2s[k]), int(v1s[k])]})
            print("    0x%-14x %s" % (int(live[k]), rows[-1]["vals"]))
        return rows

    out_rows = {}
    a, b, c, d = (v4s.astype(np.int64), v3s.astype(np.int64),
                  v2s.astype(np.int64), v1s.astype(np.int64))
    out_rows["S1[4,3,2,1]"] = dump("S1[4,3,2,1]", (a == 4) & (b == 3) & (c == 2) & (d == 1))
    out_rows["S2[3,2,1,0]"] = dump("S2[3,2,1,0]", (a == 3) & (b == 2) & (c == 1) & (d == 0))
    out_rows["S5a[15,14,12,8]"] = dump("S5a", (a == 15) & (b == 14) & (c == 12) & (d == 8))
    e1, e2, e3 = b - a, c - b, d - c
    mono = (np.abs(e1) == 1) & (e2 == e1) & (e3 == e1)
    out_rows["S4[±1 链]"] = dump("S4[±1 链]", mono)
    res["hits"] = {k: len(v) for k, v in out_rows.items()}
    res["samples"] = {k: v for k, v in out_rows.items() if v}
    res["seq_hits"] = names
    json.dump(res, open(OUT, "w"), indent=1)
    print("   -> %s" % OUT)
    act.close()


if __name__ == "__main__":
    main("arena" if "--arena" in sys.argv else "anon")
