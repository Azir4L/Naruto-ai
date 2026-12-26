#!/usr/bin/env python
"""pos_val.py —— 按「已知坐标值」直接搜内存定位 Transform（不靠差分）。

为什么换这个方法
----------------
1. **复位只会重置敌人，不会重置我**（用户 m21162 提示）。
   所以以前「复位 → A → 走 E → B」里，我方一直停在 +x 板边：
   实测 E 方向帧差只有 2.29，而 W 是 36.81 —— 朝墙走当然位移为 0。
   这就是我十几次 `movers 0` 的真正原因。

2. 复位后**敌人的坐标是固定值 `(4.0, -2.0, 2.8)`**（历史定位输出：
   `0x7da7797bcab0 [4.0,-2.0,2.8] -> [3.96,-2.74,2.06] moved=1.05`）。
   这么干净的三元组在内存里极罕见，可以按值精搜，一次成功率高得多。

3. 搜到之后用「召唤敌人（改变敌人位置）」做因果验证：
   召唤会把敌人传送到我们身边，若该地址的值随之变成我方坐标 = 找到真身。

扫描代价：4 MB 一块 + 6 ms 限速，实测 repro_scan 读完 3.8 GB 都没把游戏读崩。

用法
----
    py pos_val.py --opp                 # 复位后按 (4,-2,2.8) 搜敌人
    py pos_val.py --opp --tol 0.08 --max-mb 2600
    py pos_val.py --self --x 7.74 --y -2.68 --z 1.90   # 已知坐标时直接搜
    py pos_val.py --check
"""
import os
import sys
import json
import time
import struct
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
CHUNK_MB = 4
THROTTLE = 0.006
SKIP = ("/dev/", "dalvik", "gralloc", "EGL", "jit", "media", "vdso", "vvar",
        "(deleted)", "ashmem", "memfd", "libhoudini", ".so", ".oat", ".vdex", ".art")


def segs(pid, max_mb=2600):
    import relaunch as R
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    rows = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        name = p[5] if len(p) > 5 else ""
        if any(k in name for k in SKIP):
            continue
        lo, hi = p[0].split("-")
        lo, hi = int(lo, 16), int(hi, 16)
        if hi <= lo:
            continue
        rows.append((lo, hi - lo, name))
    rows.sort(key=lambda r: -r[1])
    rows = [(lo, ln, n) for lo, ln, n in rows if ln <= 240 * 1024 * 1024]
    tot, keep = 0, []
    for lo, ln, n in rows:
        if tot + ln > max_mb * 1024 * 1024:
            break
        keep.append((lo, ln, n))
        tot += ln
    return keep, tot


def scan(rd, lo, ln, tgt, tol, found, limit=400):
    """在 [lo, lo+ln) 里找 float32 三元组 ≈ tgt。"""
    step = CHUNK_MB * 1024 * 1024
    tx, ty, tz = tgt
    off = 0
    while off < ln:
        n = min(step, ln - off)
        n -= n % 4
        if n < 16:
            break
        try:
            buf, _ = rd.read_block(lo + off, n)
        except Exception:
            break
        f = np.frombuffer(buf, dtype=np.float32)
        if len(f) >= 3:
            a, b, c = f[:-2], f[1:-1], f[2:]
            with np.errstate(invalid="ignore"):
                ok = ((np.abs(a - tx) <= tol) & (np.abs(b - ty) <= tol)
                      & (np.abs(c - tz) <= tol))
            idx = np.nonzero(ok)[0]
            for i in idx:
                found.append(lo + off + int(i) * 4)
                if len(found) >= limit:
                    return True
        off += n
        if THROTTLE:
            time.sleep(THROTTLE)
    return False


def read3(rd, addr, n=3, gap=0.2):
    vals = []
    for _ in range(n):
        try:
            buf, _ = rd.read_block(addr, 12)
            vals.append(struct.unpack("<3f", buf))
        except Exception:
            vals.append(None)
        time.sleep(gap)
    good = [v for v in vals if v and all(abs(x) < 1e5 and x == x for x in v)]
    if not good or len(good) != len(vals):
        return False, (good[-1] if good else None)
    ok = all(max(s) - min(s) < 0.06
             for s in zip(*[(v[0], v[1], v[2]) for v in good]))
    return ok, good[-1]


def save(side, addr, pos):
    d = {}
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            d = {}
    d["%s_cur" % side] = hex(addr)
    d["%s_t" % side] = hex(addr)
    d["%s_pos" % side] = [round(v, 3) for v in pos]
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[val] 写入 %s  %s=%s pos=%s"
          % (CACHE, side, hex(addr), [round(v, 2) for v in pos]))


def find_opp(pid, rd, tol=0.06, max_mb=2600):
    import relaunch as R
    import panel as P

    R.tap(1024, 88)                      # 复位：敌人回 (4.0,-2.0,2.8)，我不动
    time.sleep(1.6)
    tgt = (4.0, -2.0, 2.8)
    rows, tot = segs(pid, max_mb)
    print("[val] opp: 目标 %s  扫 %d 段 / %.0f MB" % (tgt, len(rows), tot / 1048576.0))
    t0 = time.time()
    found = []
    for i, (lo, ln, n) in enumerate(rows):
        if scan(rd, lo, ln, tgt, tol, found):
            break
        if i % 10 == 0:
            print("   %d/%d 段  命中 %d  已用 %.0fs"
                  % (i, len(rows), len(found), time.time() - t0))
    print("[val] 初筛命中 %d 个  用时 %.1fs" % (len(found), time.time() - t0))

    kept = []
    for a in found:
        ok, cur = read3(rd, a)
        if ok and abs(cur[0] - 4.0) < 0.15 and abs(cur[2] - 2.8) < 0.15:
            kept.append((a, cur))
    print("[val] 连读稳定且仍在目标位 %d 个" % len(kept))

    # 因果验证：召唤敌人 → 它的位置应该变成我附近
    if kept:
        P.summon_enemy()
        time.sleep(1.0)
        print("[val] 召唤后复查：")
        for a, _ in kept[:8]:
            ok, cur = read3(rd, a, n=2, gap=0.25)
            moved = cur and (abs(cur[0] - 4.0) > 0.4 or abs(cur[2] - 2.8) > 0.4)
            print("   %s -> %s  %s"
                  % (hex(a), [round(v, 2) for v in cur] if cur else None,
                     "★移动了" if moved else "没动"))
            if moved:
                return a, cur
    return 0, None


def find_self(pid, rd, x, y, z, tol=0.12, max_mb=2600):
    rows, tot = segs(pid, max_mb)
    print("[val] self: 目标 (%s,%s,%s)  扫 %d 段 / %.0f MB"
          % (x, y, z, len(rows), tot / 1048576.0))
    found = []
    for i, (lo, ln, n) in enumerate(rows):
        if scan(rd, lo, ln, (x, y, z), tol, found):
            break
    print("[val] 初筛命中 %d 个" % len(found))
    for a in found:
        ok, cur = read3(rd, a)
        if ok:
            print("[val] self 命中 %s  %s" % (hex(a), [round(v, 2) for v in cur]))
            return a, cur
    return 0, None


def check():
    import nrt_state as S
    pid = S._pid_int()
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    rd.set_pid(pid)
    if not os.path.exists(CACHE):
        print("!! 没有缓存")
        return
    d = json.load(open(CACHE, encoding="utf-8"))
    print("[val] pid=%d  cache_pid=%s" % (pid, d.get("pid")))
    for side in ("self", "opp"):
        a = d.get(side + "_cur")
        if not a:
            continue
        try:
            buf, _ = rd.read_block(int(a, 16), 12)
            x, y, z = struct.unpack("<3f", buf)
            print("  %-4s %s  (%7.2f,%7.2f,%7.2f)" % (side, a, x, y, z))
        except Exception as e:
            print("  %-4s %s  失败 %s" % (side, a, str(e)[:40]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--opp", action="store_true")
    ap.add_argument("--self", action="store_true")
    ap.add_argument("--x", type=float)
    ap.add_argument("--y", type=float)
    ap.add_argument("--z", type=float)
    ap.add_argument("--tol", type=float, default=0.06)
    ap.add_argument("--max-mb", type=int, default=2600)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    if a.check:
        check()
        return

    import nrt_state as S
    pid = S._pid_int()
    if not pid:
        print("!! 游戏不在前台")
        return
    rd = S.reader()
    rd.set_pid(pid)
    print("[val] pid=%d" % pid)

    if a.self:
        if a.x is None:
            print("!! --self 需要 --x --y --z")
            return
        addr, pos = find_self(pid, rd, a.x, a.y, a.z, a.tol, a.max_mb)
        if addr:
            save("self", addr, pos)
    else:
        addr, pos = find_opp(pid, rd, a.tol, a.max_mb)
        if addr:
            save("opp", addr, pos)
        else:
            print("!! 没找到 opp")


if __name__ == "__main__":
    main()
