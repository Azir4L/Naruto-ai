# -*- coding: utf-8 -*-
"""★ box_hunt.py — 不注入、不扫全内存：按 klass 指针在匿名 rw 段里捞判定框实例。

为什么这条路成立：
  1. klass_index 已给出 AnimationBoxData / AttackBox / AOEScriptArg ... 的精确 klass 地址；
  2. il2cpp 对象的 +0x00 就是 klass*，所以「堆里该类所有实例」= 扫 8 字节值 == klass；
  3. 之前从 actor 顺指针只能看到对象池里那一个（训练场恒 0），改全堆捞能列同帧所有活对象。

性能（本段实测）：
  - 全段（含 .so 文件映射）= 8711 段 / 40 GB → 无意义，必须只扫匿名 rw；
  - 匿名 rw = 58 段 / **1952 MB**；
  - **绝不能逐 8 字节跑 Python 循环**（2 GB = 2.4 亿次比较，>5 分钟没完）；
    用 numpy `np.isin(np.frombuffer(b,'<u8'), targets)` → 每 224 KB 块 <1 ms。
  - 实测传输 ~50 MB/s（nrtread 的 B 命令），1952 MB ≈ 40 s/轮。

用法：
  py -u box_hunt.py --list                # 只列 klass（读缓存，不碰设备）
  py -u box_hunt.py --scan 20             # 扫 20 s，实时 dump 每个活对象
  py -u box_hunt.py --scan 20 --fire 12   # 先放 skill3 再扫（判定框只在判定帧活着）
"""
import argparse, os, struct, sys, time
sys.path.insert(0, os.getcwd())
import numpy as np

TARGETS = ["AnimationBoxData", "AttackBox", "AOEScriptArg", "AreaTestScriptArg",
           "AreaParamInstance", "HitArea", "BoxInfo", "SkillModel", "SkillHurtArg",
           "AISkillConfig", "FrameRange", "AttackInfo"]


def list_only():
    import klass_index as KI
    d = KI.load()
    print("cached pid %s  classes %d" % (d.get("pid"), len(d.get("names") or {})))
    for nm in TARGETS:
        recs = KI.recs(nm) or []
        if not recs:
            print("  %-20s [无]" % nm); continue
        print("  %-20s klass=%s" % (nm, ", ".join("%#x" % r["klass"] for r in recs)))


def klass_map():
    import klass_index as KI
    out = {}
    for nm in TARGETS:
        for r in (KI.recs(nm) or []):
            out.setdefault(r["klass"], []).append(nm)
    return out


def _segs(rd, min_mb=4):
    import il2obj
    # KI.maps() 返回 4 元组 (lo,hi,perms,name)；匿名段的 name 是**空串**不是 "[anon]"
    segs = [s for s in il2obj._segs(rd)
            if "r" in s[2] and "w" in s[2] and not s[3]
            and (s[1] - s[0]) > min_mb * 1024 * 1024]
    segs.sort(key=lambda s: -(s[1] - s[0]))
    return segs


def sweep(rd, segs, targets):
    """扫一遍，返回 [(klass, addr)]

    性能：`np.isin` 对 2.4 亿个 u64 × 12 个目标要排序 + searchsorted，实测慢到不可用。
    改成「先按高 24 位预筛 + 逐个显式比较」（所有 klass 都在 0x78ad2xxx 一带，
    预筛一次就能把候选压到个位数，再 12 次 == 很快）。
    """
    tlist = sorted(targets)
    arr = [np.uint64(t) for t in tlist]
    hi_mask = np.uint64(0xFFFFFF000000)   # 粗略预筛：只比高 24 位
    hi_set = sorted(set(int(t) >> 24 for t in tlist))
    hits = []
    for lo, hi, _p, _nm in segs:
        a = lo
        while a < hi:
            ln = min(CHUNK, hi - a)
            try:
                b = rd.block_bin(a, ln)
            except Exception:
                a += ln - OV
                continue
            n = (len(b) // 8) * 8
            if n >= 8:
                v = np.frombuffer(b[:n], dtype="<u8")
                top = (v & hi_mask) >> np.uint64(24)
                cand = np.zeros(len(v), dtype=bool)
                for h in hi_set:
                    cand |= (top == np.uint64(h))
                if cand.any():
                    idx = np.flatnonzero(cand)
                    sub = v[idx]
                    m = np.zeros(len(sub), dtype=bool)
                    for t in arr:
                        m |= (sub == t)
                    for j in np.flatnonzero(m).tolist():
                        hits.append((int(sub[j]), a + int(idx[j]) * 8))
            a += ln - OV
    return hits


CHUNK = 224 * 1024
OV = 0x40


def scan(secs, fire=None, min_mb=4):
    import relaunch as R, nrtread as NR, il2obj
    km = klass_map()
    if not km:
        print("no klass"); return
    rd = NR.open_reader()
    pid = int(R.pid())
    if int(rd.pid()) != pid:
        rd.set_pid(pid)
    segs = _segs(rd, min_mb)
    print("目标 klass %d 个；匿名 rw 段 %d 个 / %.0f MB"
          % (len(km), len(segs), sum(s[1] - s[0] for s in segs) / 1e6))

    act = None
    if fire is not None:
        import nrt_hold as H
        from nrtnet import ActClient
        act = ActClient()
        H.press(act, fire)
        act.close(); act = None

    t0 = time.time()
    seen = {}
    rounds = 0
    while time.time() - t0 < secs:
        rounds += 1
        hits = sweep(rd, segs, km.keys())
        new = 0
        for k, addr in hits:
            if addr in seen:
                continue
            seen[addr] = k; new += 1
            print("\n[%5.2fs r%d] %s @ %#x" % (time.time() - t0, rounds, km[k][0], addr))
            try:
                rows = il2obj.dump(addr, max_off=0x220, clean=True, verbose=False)
                for off, fname, kind, val in rows:
                    print("     +0x%04x %-30s %-6s %s" % (off, fname, kind, val))
            except Exception as e:
                print("     dump fail %s" % e)
        print("  r%d @%.1fs: 本遍命中 %d，新增 %d，累计对象 %d"
              % (rounds, time.time() - t0, len(hits), new, len(seen)))
    if act:
        act.close()
    rd.close()
    print("\n=== 共 %d 个活对象（%d 轮） ===" % (len(seen), rounds))
    for addr, k in sorted(seen.items()):
        print("   %#x  %s" % (addr, km[k][0]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--scan", type=float, default=0.0)
    ap.add_argument("--fire", type=int, default=None)
    ap.add_argument("--min-mb", type=float, default=4.0)
    a = ap.parse_args()
    if a.list or a.scan <= 0:
        list_only()
    else:
        scan(a.scan, a.fire, a.min_mb)
