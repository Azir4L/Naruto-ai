#!/usr/bin/env python
"""pos_rebuild.py —— 一条命令重建「我方 + 敌方」实时坐标（游戏崩溃/重开后必跑）。

为什么要它
----------
游戏崩溃重开后 pid 变了、Fighter 对象全部重建，`models/pos_field.json` 里的两个
地址立刻失效（读出来是 -66005 这类垃圾）。以前要手工跑三四个脚本、再人工核对，
现在一次跑完。

阶段 1：我方（撞墙法 + 逐候选验证）
    短按复位 → 走 D 3.0 s 顶 +x 墙 → 快照 A → 走 A 5.0 s 顶 -x 墙 → 快照 B
    → 找 |Δx| ≈ 场地宽 15.30 且 |Δy|<0.35 |Δz|<1.2 的三元组
    → 逐个验证：静置 1.0 s 不变 + 走 D 0.9 s 后 x 增加、y/z 不变

阶段 2：敌方（薄壳扫描 + A/B/C 三项裁决）
    短按复位 → 开面板 → 点「改变敌人位置」→ 全段扫「离我方 0.02~1.2 的地面距离」
    → 候选出 A：召唤贴身  B：走开 3 m 不召唤时不跟着动  C：再召唤又回身边

**永远用短按复位 `R.tap(1024, 88)`**；长按（`input swipe ... 1600`）会整局重开、
把对象全重建，白跑一遍。

用法
----
    py pos_rebuild.py              # 全流程 + 写回 models/pos_field.json
    py pos_rebuild.py --skip-wall  # 已知我方地址，只重找敌方
    py pos_rebuild.py --self 0x780dc780eac0 --skip-wall
"""
import os
import sys
import math
import time
import json
import struct
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
MAXB = 256 * 1024
SQ2 = math.sqrt(2.0)
SEG_DEFAULT = (0x780dc0000000, 0x780dcc000000)
WIDTH = 15.30
SQ = math.sqrt(2.0)


# ---------------------------------------------------------------- 几何

def grd(a, b):
    dx = a[0] - b[0]
    dh = ((a[1] - b[1]) + (a[2] - b[2])) / SQ2
    return math.sqrt(dx * dx + dh * dh)


def r3(a):
    rd = nrtread.open_reader()
    v = rd.read_f32([a, a + 4, a + 8])
    return (v[0], v[1], v[2])


def readseg(rd, lo, hi):
    """整段读成 float32。未映射的块用 0 填（旧版一遇 unreadable 就整段失败）。"""
    parts = []
    a = lo
    bad = 0
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            parts.append(rd.block_bin(a, n))
        except Exception:
            parts.append(b"\x00" * n)
            bad += 1
        a += n
    if bad:
        print("        （%d/%d 块不可读，已用 0 填）" % (bad, len(parts)))
    return np.frombuffer(b"".join(parts), dtype="<f4").copy()


def pick_seg():
    """挑「角色所在的那一段」。

    ★ 2026-11-05 修：原来固定取最大的匿名 rw 段，但**段的大小排序每局都变**。
      今天实测：最大段 0x76e670000000（192 MB）里一个候选都没有，而血量表
      （HealthBar 组件，跟角色坐标同一个堆）落在 0x76e59139f000（108 MB）。
      撞墙法于是报「|Δx|≈15.30 候选 636 个 / 不同起点 56 组 / 无候选通过验证」。
      现在改为：**优先取包含血量表的那一段**，取不到再退回最大段。
    """
    try:
        import pos_quat as PQ
        # ★ limit 必须显式给：big_segs 的默认 MAX_SEGS=3，只返回最大的 3 段。
        #   血量表所在的段（108 MB）排第 5，默认调用根本看不到它。
        segs = [s for s in PQ.big_segs(min_bytes=8 * 1024 * 1024, limit=60)
                if s[0] >= 0x1000000000]
        try:
            import json
            hp = json.load(open(os.path.join(HERE, "..", "models", "hp_side.json"),
                                encoding="utf-8"))
            for a in (hp.get("self"), hp.get("opp")):
                if not a:
                    continue
                a = int(a)
                for lo, hi in segs:
                    if lo <= a < hi:
                        print("[self] 段改用血量表所在段 0x%x (%.0f MB)"
                              % (lo, (hi - lo) / 1048576.0))
                        return lo, hi
        except Exception as e:
            print("[self] 按血量表选段失败：%s" % e)
        if segs:
            segs.sort(key=lambda s: s[1] - s[0], reverse=True)
            return segs[0]
    except Exception as e:
        print("[self] pick_seg 失败：%s" % e)
    return SEG_DEFAULT


# ---------------------------------------------------------------- 动作

def press_reset():
    import panel as P
    R.tap(*P.HUD_RESET, wait=1.6)
    time.sleep(0.8)


def act_client():
    import nrtnet
    import nrt_stick
    act = nrtnet.ActClient()
    nrt_stick.ensure(act, force=True)
    return act


def move(act, dir_idx, hold):
    import nrt_stick
    nrt_stick.move_dir(act, dir_idx, hold=hold, settle=0.35)
    time.sleep(0.25)


def open_panel():
    import panel as P
    R.tap(*P.OPEN, wait=0.7)


def close_panel():
    import panel as P
    R.tap(*P.CLOSE, wait=0.5)


def summon():
    import panel as P
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.4)


# ---------------------------------------------------------------- 阶段 1

def find_self(lo=None, hi=None):
    if lo is None or hi is None:
        return find_self_all()
    rd = nrtread.open_reader()
    act = act_client()
    print("[self] 段 0x%x-0x%x (%.0f MB)" % (lo, hi, (hi - lo) / 1048576))

    press_reset()
    print("[self] 走 D 3.0 s → 顶 +x 墙")
    move(act, 2, 3.0)
    A = readseg(rd, lo, hi)
    print("[self] 走 A 5.0 s → 顶 -x 墙")
    move(act, 6, 5.0)
    B = readseg(rd, lo, hi)

    n = min(A.size, B.size)
    A, B = A[:n], B[:n]
    ax, ay, az = A[:-2], A[1:-1], A[2:]
    bx, by, bz = B[:-2], B[1:-1], B[2:]
    dx, dy, dz = bx - ax, by - ay, bz - az
    with np.errstate(invalid="ignore"):
        ok = (np.abs(dx) > WIDTH - 0.8) & (np.abs(dx) < WIDTH + 0.8)
        ok &= (np.abs(dy) < 0.35) & (np.abs(dz) < 1.2)
        ok &= (np.abs(ay) < 12) & (np.abs(az) < 12) & (np.abs(ax) < 16)
        ok &= (ay < 2) & (ay > -8)
        # 站立判据：缓冲区的地面不是 y=const，而是 |y-z| 恒定（法线 (0,1,-1)/√2）
        ok &= np.abs(ay - az) < 0.35
        ok &= np.abs(by - bz) < 0.35
    sel = np.nonzero(ok)[0]
    print("[self] |Δx|≈%.2f 候选 %d 个" % (WIDTH, sel.size))
    if sel.size == 0:
        return 0

    # 分族去重（同值副本很多）
    uniq = {}
    for i in sel:
        i = int(i)
        key = tuple(round(float(v), 3) for v in A[i:i + 3])
        uniq.setdefault(key, []).append(lo + i * 4)
    print("[self] 不同起点 %d 组" % len(uniq))

    tested = 0
    for key, addrs in uniq.items():
        for addr in addrs[:2]:
            tested += 1
            p0 = r3(addr)
            time.sleep(1.0)
            p1 = r3(addr)
            still = grd(p0, p1) < 0.02
            if not still:
                continue
            move(act, 2, 0.9)
            p2 = r3(addr)
            dxx = p2[0] - p1[0]
            keep = abs(p2[1] - p1[1]) < 0.25 and abs(p2[2] - p1[2]) < 0.25
            standing = abs(p2[1] - p2[2]) < 0.45        # 必须站在地面上
            print("  0x%012x %s 静置%.3f 走D后Δx=%+.3f dz/dy保持=%d 站立=%d  %s"
                  % (addr, tuple(round(v, 3) for v in p0), grd(p0, p1), dxx, keep,
                     standing,
                     "★" if (abs(dxx) > 0.6 and keep and standing) else ""))
            if abs(dxx) > 0.6 and keep and standing:
                print("[self] 选定 0x%x = %s" % (addr, tuple(round(v, 3) for v in p2)))
                return addr
        if tested > 40:
            break
    print("[self] 无候选通过验证")
    return 0


# ---------------------------------------------------------------- 阶段 2

def _verify_cands(addrs, act, limit=40):
    """对候选做「静置不变 + D/A 往返对称位移 + 站地」复核，返回首个通过的地址。

    ★ 2026-11-05 修（两次）：
      第一版每个候选都 `move(D, 0.9)` 一次 → 十几个候选后角色被顶死在 +x 墙，
        后续候选 dxx 恒 0，40 组全灭。
      第二版改成「先 A 0.8 再 D 0.8」→ 但 `find_self_all()` 结束时角色停在
        **-x 墙**（它最后一步是 A 5.0 s），第一步走 A 直接被墙挡住，d1=0
        永远不满足 `d1 < -0.4`，75 组全灭。实测日志印证：`不同起点 75 组` 后无一命中。
      现在改成：**先把角色从 -x 墙挪回中场（D 2.0 s）**，然后每轮
        D 0.8 s（应 +x）→ A 0.8 s（应 -x），净位移≈0，可连测几十组。
    """
    uniq = {}
    rd = nrtread.open_reader()
    for ad in addrs:
        k = tuple(round(float(v), 3) for v in rd.read_f32([ad, ad + 4, ad + 8]))
        uniq.setdefault(k, []).append(ad)
    print("[self] 不同起点 %d 组" % len(uniq))
    move(act, 2, 2.0)          # 离开 -x 墙，回中场（否则第一步走 D 前已在墙上）
    tested = 0
    for key, lst in uniq.items():
        for addr in lst[:2]:
            tested += 1
            p0 = r3(addr)
            time.sleep(0.9)
            p1 = r3(addr)
            still = grd(p0, p1) < 0.02
            if not still:
                continue
            move(act, 2, 0.8)
            p2 = r3(addr)
            move(act, 6, 0.8)
            p3 = r3(addr)
            d1 = p2[0] - p1[0]
            d2 = p3[0] - p2[0]
            keep = (abs(p2[1] - p1[1]) < 0.25 and abs(p2[2] - p1[2]) < 0.25
                    and abs(p3[1] - p1[1]) < 0.25 and abs(p3[2] - p1[2]) < 0.25)
            standing = abs(p3[1] - p3[2]) < 0.45
            good = (d1 > 0.4 and d2 < -0.4 and keep and standing)
            print("  0x%012x %s 静置%.3f 走D Δx=%+.3f 走A Δx=%+.3f yz保持=%d 站立=%d  %s"
                  % (addr, tuple(round(v, 3) for v in p0), grd(p0, p1), d1, d2, keep,
                     standing, "★" if good else ""))
            if good:
                print("[self] 选定 0x%x = %s" % (addr, tuple(round(v, 3) for v in p3)))
                return addr
        if tested > limit:
            break
    return 0


def find_self_all(min_mb=8, max_segs=60):
    """★ 2026-11-05 新增：撞墙法扫**全部大段**，不再猜「角色在哪一段」。

    为什么必须这样：本局血量表（HealthBar）在 0x76e5a9200000（74 MB），
    但角色坐标在 0x76e5a1107000（124 MB）—— 两者不是同一个堆。
    「优先取血量表所在段」这条启发式在本局直接把真身排除在外，
    扫 74 MB 段得到「候选 0 个」。全段扫一遍（约 700~900 MB）才能命中。
    实测：192 MB 段 601 个命中 / 124 MB 段 180 个 / 74 MB 段 53 个，
    其中只有 124 MB 段那族的起点形态是 (7.443,-2.000,-2.000) 且走 D 会 +1.02。
    """
    import pos_quat as PQ
    rd = nrtread.open_reader()
    act = act_client()
    segs = [s for s in PQ.big_segs(min_bytes=min_mb * 1024 * 1024, limit=max_segs)
            if s[0] >= 0x1000000000]
    print("[self] 全段扫：%d 段 / %.0f MB" % (len(segs), sum(h - l for l, h in segs) / 1048576))

    press_reset()
    print("[self] 走 D 3.0 s → 顶 +x 墙")
    move(act, 2, 3.0)
    snap = {s: readseg(rd, s[0], s[1]) for s in segs}
    print("[self] 走 A 5.0 s → 顶 -x 墙")
    move(act, 6, 5.0)

    cands = []
    for lo, hi in segs:
        A = snap[(lo, hi)]
        B = readseg(rd, lo, hi)
        n = min(A.size, B.size)
        if n < 8:
            continue
        a, b = A[:n], B[:n]
        with np.errstate(invalid="ignore"):
            dx = b[0:n - 2] - a[0:n - 2]
            dy = b[1:n - 1] - a[1:n - 1]
            dz = b[2:n] - a[2:n]
            ok = (np.abs(dx) > WIDTH - 0.8) & (np.abs(dx) < WIDTH + 0.8)
            ok &= (np.abs(dy) < 0.35) & (np.abs(dz) < 1.2)
            ok &= (np.abs(a[0:n - 2]) < 16) & (a[1:n - 1] < 2) & (a[1:n - 1] > -8)
            ok &= np.abs(a[1:n - 1] - a[2:n]) < 0.35
            ok &= np.abs(b[1:n - 1] - b[2:n]) < 0.35
        sel = np.nonzero(ok)[0]
        if sel.size:
            # ★ 预筛（2026-11-05）：撞墙后我方一定贴在 +x 墙且站在地面上，
            #   所以 x 应接近 ±7.4、y 是个负的地面高度、|y−z| 极小。
            #   不加这道预筛时 192 MB 段贡献 354 个候选（全是 (15,0,0)->(0,0,0)
            #   的累计位移缓冲），75 组里真身排到 40 组之后，验证超时全灭。
            keep = (np.abs(a[sel]) > 5.0) & (a[sel + 1] < -0.5) \
                & (np.abs(a[sel + 1] - a[sel + 2]) < 0.05)
            sel2 = sel[keep]
            print("[self]   0x%x (%.0f MB) 命中 %d → 预筛后 %d"
                  % (lo, (hi - lo) / 1048576, sel.size, sel2.size))
            cands += [lo + int(i) * 4 for i in sel2]
    print("[self] 撞墙候选合计 %d 个" % len(cands))
    if not cands:
        return 0
    return _verify_cands(cands, act)


def scan_shell(self_addr, seg_min_mb=8):
    """全段扫「离 self 地面距离 0.02~1.2 且 |y-z|<0.35」的三元组。"""
    rd = nrtread.open_reader()
    pid = int(R.pid())
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    segs = []
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or "rw" not in p[1]:
            continue
        if len(p) > 5 and p[5].startswith("/"):
            continue
        lo, hi = p[0].split("-")
        lo, hi = int(lo, 16), int(hi, 16)
        if hi - lo >= seg_min_mb * 1024 * 1024:
            segs.append((lo, hi))
    segs.sort(key=lambda r: -(r[1] - r[0]))
    self_p = r3(self_addr)
    print("[opp] 我方 %s，扫 %d 段 %.0f MB"
          % (tuple(round(v, 3) for v in self_p), len(segs),
             sum(h - l for l, h in segs) / 1048576))

    hits = []
    for lo, hi in segs:
        a = lo
        tail = None
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                # 段内可能有未映射空洞（本局实测 0x76e5a0547000 就这样），
                # 整段放弃会把真身段一起丢掉，所以只跳过这一块并断开 tail。
                tail = None
                a += nb
                continue
            # `block_bin` 在段尾/空洞前会返回**短读**（实测 buffer 比 nb 小，
            # ValueError: buffer is smaller than requested size），必须按实收长度切。
            nreal = len(buf) // 4 * 4
            if nreal < 12:
                tail = None
                a += nb
                continue
            v = np.frombuffer(buf, dtype="<f4", count=nreal // 4).astype("f4")
            base = a
            if tail is not None:
                v = np.concatenate([tail, v])
                base = a - 8
            m = len(v) - 2
            if m > 0:
                vx, vy, vz = v[0:m], v[1:m + 1], v[2:m + 2]
                with np.errstate(invalid="ignore"):
                    ok = (np.abs(vx) < 1e5) & (np.abs(vy) < 1e5) & (np.abs(vz) < 1e5)
                    ok &= (np.abs(vx) < 16) & (np.abs(vy) < 10) & (np.abs(vz) < 10)
                    ok &= np.abs(vy - vz) < 0.35
                for i in np.nonzero(ok)[0]:
                    i = int(i)
                    p = (float(v[i]), float(v[i + 1]), float(v[i + 2]))
                    d = grd(p, self_p)
                    if 0.02 < d < 1.2:
                        hits.append((base + i * 4, d, p))
            tail = v[-2:].copy() if len(v) >= 2 else None
            a += nb
    print("[opp] 薄壳内 %d 个" % len(hits))
    return hits


def adjudicate(self_addr, hits, top=20):
    """A 召唤贴身 / B 走开不跟 / C 再召唤回身边。"""
    rd = nrtread.open_reader()
    act = act_client()
    uniq = {}
    for addr, d, p in hits:
        key = tuple(round(v, 4) for v in p)
        uniq.setdefault(key, []).append(addr)
    rows = sorted(uniq.items(), key=lambda kv: grd(kv[0], r3(self_addr)))
    pick = [lst[0] for _k, lst in rows[:top]]
    print("[opp] 取距离最近的 %d 个值组进入裁决" % len(pick))

    s1 = r3(self_addr)
    p1 = {a: r3(a) for a in pick}
    close_panel()

    print("[opp] B：走 A 3.0 s（不召唤）")
    move(act, 6, 1.0)
    move(act, 6, 1.0)
    move(act, 6, 1.0)
    s2 = r3(self_addr)
    p2 = {a: r3(a) for a in pick}
    print("      我方位移 %.3f" % grd(s2, s1))

    print("[opp] C：再召唤")
    open_panel()
    summon()
    close_panel()
    s3 = r3(self_addr)
    p3 = {a: r3(a) for a in pick}

    # ════════════════════════════════════════════════════════════════
    # ★ 2026-11-06 修：C 阶段的召唤**会静默失败**
    # ════════════════════════════════════════════════════════════════
    # 实测症状（pid 2032 那一轮）：20 个候选里 11 个 `stay=0.000`
    # （= B 阶段真的没动，符合「敌人是木桩」），但它们的 `dC` 全是 10.5~11.6，
    # 正好等于我方在 B 阶段走开的 10.8 身位 —— 也就是说第二次「改变敌人位置」
    # 没生效，敌人留在原地，于是「真敌人」被 `dC<1.2` 这条门判成了失败者，
    # 而 `dC` 很小的那 5 个全是「跟着我方走的广播缓存」（`stay=10.8`）。
    # 结论：**不能因为一次召唤没生效就否掉整批候选**，必须重试。
    # 重试判据不用坐标（那是循环论证）—— 用「有没有任何一个候选的 dC 变小」
    # 当召唤是否生效的信号；三次都没变小才认输。
    for _try in range(3):
        if any(grd(p3[a], s3) < 1.2 for a in pick):
            break
        print("      [C] 召唤疑似无效（无候选靠近），重试 %d/3" % (_try + 1))
        open_panel()
        summon()
        time.sleep(0.5)
        summon()
        close_panel()
        time.sleep(0.4)
        s3 = r3(self_addr)
        p3 = {a: r3(a) for a in pick}

    print("\n  %-16s %9s %9s %9s  %s" % ("addr", "A d(self)", "B stay", "C d(self)", "裁决"))
    best = 0
    for a in pick:
        dA = grd(p1[a], s1)
        stay = grd(p2[a], p1[a])
        dC = grd(p3[a], s3)
        okA, okB, okC = dA < 1.2, stay < 0.4, dC < 1.2
        verdict = "★敌人" if (okA and okB and okC) else (
            "跟走" if (okA and okC) else (
                "静止" if (okA and okB) else "-"))
        print("  0x%012x %9.3f %9.3f %9.3f  %s  [A=%d B=%d C=%d]"
              % (a, dA, stay, dC, verdict, okA, okB, okC))
        if okA and okB and okC and not best:
            best = a
    return best


# ---------------------------------------------------------------- 保存

def save(self_addr, opp_addr):
    old = {}
    try:
        old = json.load(open(CACHE, encoding="utf-8"))
    except Exception:
        pass
    old.update({
        "pid": int(R.pid()),
        "self_t": "0x%x" % self_addr,
        "self_cur": "0x%x" % self_addr,
        "self_pos": [round(float(v), 4) for v in r3(self_addr)] if self_addr else None,
        # ★ 2026-11-06：opp_addr 为 0 时必须把 opp_cur **清掉**，不能保留旧值。
        #   以前写的是 `"0x%x" % opp_addr if opp_addr else old.get("opp_cur")`，
        #   于是「敌方没找到」这一轮把上个进程的死地址原样留在文件里，
        #   pos_live.sane() 只能靠读值判断（读到 -12345 才报错），面板会先显示
        #   一串看起来正常的假坐标。留空 → sane 立刻报「地址不存在」。
        "opp_cur": ("0x%x" % opp_addr) if opp_addr else None,
        "opp_pos": [round(float(v), 4) for v in r3(opp_addr)] if opp_addr else None,
        "ts": time.time(),
        "basis": {"x": [1, 0, 0],
                  "horiz": [0, 0.70710678, 0.70710678],
                  "up": [0, 0.70710678, -0.70710678]},
        "dist_formula": "sqrt(dx^2 + ((dy+dz)/sqrt2)^2)",
    })
    json.dump(old, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[save] %s" % CACHE)
    for k in ("pid", "self_cur", "self_pos", "opp_cur", "opp_pos"):
        print("   %-9s %s" % (k, old.get(k)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", dest="self_a", default="")
    ap.add_argument("--skip-wall", action="store_true")
    # ★ 2026-11-05 修：这里原来默认写死 SEG_DEFAULT（旧进程的 0x780dc0000000），
    #   于是 main() 永远把显式 lo/hi 传给 find_self()，pick_seg() 那条分支
    #   一次都没被执行过 —— 「优先取血量表所在段」的修复等于没上线。
    #   本局实测症状：`[self] 段 0x780dc0000000-0x780dcc000000 (192 MB)`
    #   + `768/768 块不可读` + `候选 0 个`。
    #   现在默认空串 → 传 None → find_self 内部走 pick_seg()。
    ap.add_argument("--lo", default="")
    ap.add_argument("--hi", default="")
    a = ap.parse_args()

    print("[rebuild] pid=%s" % R.pid())
    self_addr = int(a.self_a, 16) if a.self_a else 0
    if not self_addr and not a.skip_wall:
        self_addr = find_self(int(a.lo, 16) if a.lo else None,
                              int(a.hi, 16) if a.hi else None)
    if not self_addr:
        print("[rebuild] 没有我方地址，中止")
        return 1
    print("[rebuild] 我方 = 0x%x" % self_addr)

    print("[rebuild] 阶段 2：找敌方")
    press_reset()
    open_panel()
    summon()
    hits = scan_shell(self_addr)
    opp = adjudicate(self_addr, hits) if hits else 0
    if not opp:
        # ★ 2026-11-06：找不到敌方也要把**我方**落盘。
        #   以前这里直接 return 1，于是「我方已经验证通过」这个成果被丢掉，
        #   下一次跑又得从撞墙法重来（一轮 5~8 分钟）；更糟的是
        #   models/pos_field.json 会一直留着上个 pid 的地址，pos_live 读出 -12345。
        print("[rebuild] 敌方未通过裁决 —— 先落盘我方，敌方位留空")
        save(self_addr, 0)
        return 1
    save(self_addr, opp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
