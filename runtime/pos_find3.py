#!/usr/bin/env python
"""pos_find3.py —— A→移动→B 单向差分定位 self/opp（已验证可用的最简路径）。

为什么是这个做法
----------------
2026-11-03 22:42 实测：复位后 snapshot A，按 E 走 1.4 s，snapshot B：
    common 89482 个 Transform 里，位移 > 0.5 的 **只有 1 个**
    0x73a1b0272cd8  (7.74,-2.67,1.92) -> (1.22,-0.30,-0.16)
(7.74,-2.67,1.92) 正是此前成功定位到的我方复位站位。

所以「单向大位移 + 地面带 + 唯一性」就足够定位，不需要双向回摆，
也不需要「静止逐位不变」（实测角色 idle 时坐标仍在做亚像素插值，
逐位判据会把角色本体筛掉 —— 853 个幸存者全是静态场景物）。

⚠ nrtunity 报的地址可能是**被复用的内存槽**，过一会儿会被别的对象覆盖。
所以定位完必须立刻连读若干次确认稳定，再做一次反向移动复核。

用法
----
    py pos_find3.py --self
    py pos_find3.py --opp
    py pos_find3.py --both
    py pos_find3.py --check
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
GROUND = (-3.6, -1.6)
D_MIN = 0.5


def snap(pid):
    import pos_mem as PM
    out = {}
    for t in PM._scan_transforms(pid, limit=400000):
        p = t.get("pos")
        if not p or len(p) < 3:
            continue
        out[t["addr"]] = (float(p[0]), float(p[1]), float(p[2]))
    return out


def movers(A, B, dmin=D_MIN):
    out = []
    for k in set(A) & set(B):
        a, b = A[k], B[k]
        d = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
        if d < dmin:
            continue
        if not (GROUND[0] <= a[1] <= GROUND[1] or GROUND[0] <= b[1] <= GROUND[1]):
            continue
        out.append((k, a, b, d))
    out.sort(key=lambda t: -t[3])
    return out


def mv(act, idx, s=1.2):
    act.send("move %d" % idx)
    time.sleep(s)
    act.send("release")
    time.sleep(0.5)


def read_pos(rd, addr, n=4, gap=0.22):
    """连读 n 次，返回 (稳定?, 最后一次值)。"""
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
    xs = [v[0] for v in good]
    ys = [v[1] for v in good]
    zs = [v[2] for v in good]
    ok = all(max(s) - min(s) < 0.06 for s in (xs, ys, zs))
    return ok, good[-1]


def find_self(pid, rd, act, verbose=True):
    import relaunch as R
    R.tap(1024, 88)
    time.sleep(1.7)
    mv(act, 6)                      # 退离 +x 板边（复位后贴墙，朝 E 走会被夹住）
    A = snap(pid)
    mv(act, 2)                      # E
    B = snap(pid)
    cand = movers(A, B)
    if verbose:
        print("[find3] self: common %d, 位移>%.1f 且落地面带 %d 个"
              % (len(set(A) & set(B)), D_MIN, len(cand)))
        for k, a, b, d in cand[:6]:
            print("   %s  (%0.2f,%0.2f,%0.2f) -> (%0.2f,%0.2f,%0.2f)  d=%.2f"
                  % (k, a[0], a[1], a[2], b[0], b[1], b[2], d))
    for k, a, b, d in cand:
        addr = int(k, 16)
        ok, cur = read_pos(rd, addr)
        if not ok:
            if verbose:
                print("   %s 连读不稳定，跳过" % k)
            continue
        x0 = cur[0]
        mv(act, 6)                  # 反向复核
        try:
            buf, _ = rd.read_block(addr, 12)
            x1 = struct.unpack("<3f", buf)[0]
        except Exception:
            continue
        if x1 < x0 - 0.1:
            if verbose:
                print("[find3] self 命中 %s  连读稳定  x: %.2f -> %.2f" % (k, x0, x1))
            return addr, cur
        if verbose:
            print("   %s 反向不复核（x %.2f -> %.2f）" % (k, x0, x1))
    return 0, None


def find_opp(pid, rd, verbose=True):
    import panel as P
    A = snap(pid)
    P.summon_enemy()
    time.sleep(1.0)
    B = snap(pid)
    cand = movers(A, B, dmin=0.8)
    if verbose:
        print("[find3] opp: 传敌后位移>0.8 且落地面带 %d 个" % len(cand))
        for k, a, b, d in cand[:6]:
            print("   %s  (%0.2f,%0.2f,%0.2f) -> (%0.2f,%0.2f,%0.2f)  d=%.2f"
                  % (k, a[0], a[1], a[2], b[0], b[1], b[2], d))
    for k, a, b, d in cand:
        addr = int(k, 16)
        ok, cur = read_pos(rd, addr)
        if ok:
            if verbose:
                print("[find3] opp 命中 %s  当前 (%0.2f,%0.2f,%0.2f)"
                      % (k, cur[0], cur[1], cur[2]))
            return addr, cur
    return 0, None


def save(pid, self_addr=0, opp_addr=0, self_pos=None, opp_pos=None):
    d = {}
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            d = {}
    d["pid"] = pid
    if self_addr:
        d["self_cur"] = hex(self_addr)
        d["self_t"] = hex(self_addr)
    if opp_addr:
        d["opp_cur"] = hex(opp_addr)
        d["opp_t"] = hex(opp_addr)
    if self_pos:
        d["self_pos"] = [round(v, 3) for v in self_pos]
    if opp_pos:
        d["opp_pos"] = [round(v, 3) for v in opp_pos]
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[find3] 写入 %s" % CACHE)


def check():
    import nrt_state as S
    pid = S._pid_int()
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    rd.set_pid(pid)
    d = json.load(open(CACHE, encoding="utf-8"))
    print("[find3] pid=%d cache_pid=%s" % (pid, d.get("pid")))
    for side in ("self", "opp"):
        a = d.get(side + "_cur")
        if not a:
            continue
        try:
            buf, _ = rd.read_block(int(a, 16), 12)
            x, y, z = struct.unpack("<3f", buf)
            print("  %-4s %s  (%7.3f, %7.3f, %7.3f)" % (side, a, x, y, z))
        except Exception as e:
            print("  %-4s %s  读失败 %s" % (side, a, str(e)[:50]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", action="store_true")
    ap.add_argument("--opp", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    if a.check:
        check()
        return
    do_self = a.self or a.both or not (a.self or a.opp)
    do_opp = a.opp or a.both

    import nrt_state as S
    from nrtnet import ActClient
    pid = S._pid_int()
    if not pid:
        print("!! 游戏不在前台")
        return
    rd = S.reader()
    rd.set_pid(pid)
    act = ActClient()
    print("[find3] pid=%d" % pid)

    sa, sp = 0, None
    if do_self:
        sa, sp = find_self(pid, rd, act)
    oa, op = 0, None
    if do_opp:
        oa, op = find_opp(pid, rd)
    save(pid, sa, oa, sp, op)
    if sp and op:
        dist = ((sp[0] - op[0]) ** 2 + (sp[2] - op[2]) ** 2) ** 0.5
        print("[find3] 距离 = %.2f 身位" % dist)


if __name__ == "__main__":
    main()
