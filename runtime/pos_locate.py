#!/usr/bin/env python
"""pos_locate.py —— 最终版坐标定位器（避开所有已知陷阱）。

本文件把所有踩过的坑固化成代码约束
--------------------------------
1. **注入判活必须四向取最大**：复位只重置敌人、不重置我方（用户 m21162），
   我方经常停在 +x 板边，朝 E 走不动。实测帧差 E=2.29 / W=36.81 / N=28.29。
   以前固定用 E 测，把「撞墙」误判成「注入失效」，误报重启十几次。

2. **位置在匹配窗口的 +0x10**，不是 addr 本身。
   nrtunity 的 tentry.addr 是窗口起点，四元数占 w[0..3]，位置是 w[4..6]。
   以前直接读 addr 拿到的是四元数，看起来像 (0,1.165,1.19) / (0,0,0)，
   于是误判「内存槽被复用」—— 实际上那个 Transform 一直稳定存在。

3. **判定要走「不贴墙的方向」**：W / N 优先，E 最后。

4. **定位后必须立刻做因果复核**：反向走一步，位置应当朝反方向变化。

用法
----
    py pos_locate.py --self
    py pos_locate.py --opp
    py pos_locate.py --check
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
POS_OFF = 0x10                  # 位置在匹配窗口内的偏移
GOOD_DIRS = (6, 0)              # W, N —— 不贴墙
# 人物站立高度带。历史所有成功定位的 y 都是 -2.68；
# -1.26 那一层是相机/跟随体或别的挂点，位移跨度能到 15 身位。
BOX_X, BOX_Y, BOX_Z = (-12, 12), (-3.0, -2.4), (-8, 8)
STEP_MIN, STEP_MAX = 0.25, 6.0   # 一步的真实位移范围（超 6 身位 = 被打飞/传送）


def _rd():
    import nrt_state as S
    pid = S._pid_int()
    if not pid:
        raise SystemExit("!! 游戏不在前台")
    rd = S.reader()
    rd.set_pid(pid)
    return rd, pid


def snap(pid):
    """{(窗口地址 + 0x10): (x,y,z)} —— 用正确偏移。"""
    import pos_mem as PM
    out = {}
    for t in PM._scan_transforms(pid, limit=400000):
        p = t["pos"]
        if not p or len(p) < 3:
            continue
        out[int(t["addr"], 16) + POS_OFF] = (float(p[0]), float(p[1]), float(p[2]))
    return out


def in_box(p):
    return (BOX_X[0] <= p[0] <= BOX_X[1] and BOX_Y[0] <= p[1] <= BOX_Y[1]
            and BOX_Z[0] <= p[2] <= BOX_Z[1])


def mv(act, idx, s=1.25):
    act.send("move %d" % idx)
    time.sleep(s)
    act.send("release")
    time.sleep(0.65)


def movers(A, B, dmin=STEP_MIN, dmax=STEP_MAX):
    rows = []
    for k in set(A) & set(B):
        a, b = A[k], B[k]
        d = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
        if d < dmin or d > dmax:
            continue
        if not (in_box(a) and in_box(b)):
            continue
        # 走位不该改高度（除非被击飞）
        if abs(b[1] - a[1]) > 0.35:
            continue
        rows.append((k, a, b, d))
    rows.sort(key=lambda t: -t[3])
    return rows


def read_pos(rd, addr, n=3, gap=0.2):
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
    ok = all(max(s) - min(s) < 0.06 for s in zip(*good))
    return ok, good[-1]


def find_self(rd, pid, no_phase=False):
    import act_guard as AG
    act = AG.ensure(tries=3)
    for d in GOOD_DIRS:
        A = snap(pid)
        mv(act, d)
        B = snap(pid)
        cand = movers(A, B)
        print("[locate] self 走 %d 方向：common %d, 候选 %d 个"
              % (d, len(set(A) & set(B)), len(cand)))
        for k, a, b, d0 in cand[:8]:
            print("   0x%x  (%6.2f,%6.2f,%6.2f) -> (%6.2f,%6.2f,%6.2f)  d=%.2f"
                  % (k, a[0], a[1], a[2], b[0], b[1], b[2], d0))
        for k, a, b, d0 in cand:
            ok, cur = read_pos(rd, k)
            if not ok:
                continue
            back = 2 if d == 6 else 4          # 反向
            mv(act, back)
            try:
                buf, _ = rd.read_block(k, 12)
                after = struct.unpack("<3f", buf)
            except Exception:
                continue
            axis = 0 if d in (2, 6) else 2
            moved_back = (after[axis] - cur[axis]) * (b[axis] - a[axis]) < 0
            if moved_back:
                print("[locate] self 命中 0x%x  连读稳定  %s -> %s"
                      % (k, [round(v, 2) for v in cur], [round(v, 2) for v in after]))
                return k, after
            print("   0x%x 反向不回摆（%s -> %s）" % (k, round(cur[axis], 2),
                                                       round(after[axis], 2)))
    return 0, None


def find_opp(rd, pid):
    import panel as P
    A = snap(pid)
    P.summon_enemy()
    time.sleep(1.1)
    B = snap(pid)
    cand = movers(A, B, dmin=0.8)
    print("[locate] opp 召唤后候选 %d 个" % len(cand))
    for k, a, b, d0 in cand[:8]:
        print("   0x%x  (%6.2f,%6.2f,%6.2f) -> (%6.2f,%6.2f,%6.2f)  d=%.2f"
              % (k, a[0], a[1], a[2], b[0], b[1], b[2], d0))
    for k, a, b, d0 in cand:
        ok, cur = read_pos(rd, k)
        if ok:
            print("[locate] opp 命中 0x%x  %s" % (k, [round(v, 2) for v in cur]))
            return k, cur
    return 0, None


def save(pid, side, addr, pos):
    d = {}
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            d = {}
    d["pid"] = pid
    d["%s_cur" % side] = hex(addr)
    d["%s_t" % side] = hex(addr - POS_OFF)     # 窗口起点（nrtunity 的 addr）
    d["%s_pos" % side] = [round(v, 3) for v in pos]
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[locate] 写入 %s  %s_cur=%s pos=%s"
          % (CACHE, side, hex(addr), [round(v, 2) for v in pos]))


def read_pair(rd=None):
    """给面板/环境用：返回 {self:(x,y,z), opp:(x,y,z), dist}。"""
    if rd is None:
        rd, pid = _rd()
    else:
        import nrt_state as S
        pid = S._pid_int()
    d = json.load(open(CACHE, encoding="utf-8"))
    if d.get("pid") != pid:
        return None
    out = {}
    for side in ("self", "opp"):
        a = d.get(side + "_cur")
        if not a:
            return None
        try:
            buf, _ = rd.read_block(int(a, 16), 12)
            out[side] = struct.unpack("<3f", buf)
        except Exception:
            return None
    out["dist"] = ((out["self"][0] - out["opp"][0]) ** 2
                   + (out["self"][2] - out["opp"][2]) ** 2) ** 0.5
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", action="store_true")
    ap.add_argument("--opp", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rd, pid = _rd()
    print("[locate] pid=%d" % pid)

    if a.check:
        r = read_pair(rd)
        print("[locate] %s" % (r if r else "缓存失效（pid 变了）"))
        return

    do_self = a.self or a.both or not (a.self or a.opp)
    do_opp = a.opp or a.both
    if do_self:
        k, p = find_self(rd, pid)
        if k:
            save(pid, "self", k, p)
    if do_opp:
        k, p = find_opp(rd, pid)
        if k:
            save(pid, "opp", k, p)


if __name__ == "__main__":
    main()
