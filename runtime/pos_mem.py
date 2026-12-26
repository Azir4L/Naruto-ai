#!/usr/bin/env python
"""读 self / opp 的世界坐标（内存，非视觉）。

坐标系（实测）：
    x ∈ 约 [-7.4, +4.0]   横向，1.0 ≈ 1 个身位（场地 X 10 身位）
    y ∈ 约 [-2.7, -0.7]   高度轴（Unity 里 y 是竖直）
    z ∈ 约 [-3.5, +2.8]   纵深（场地 Y/Z 4 身位）

字段位置：Transform 结构 = Quaternion(4 float) + Vector3 position(3) + Vector3 scale(3)
    pos = base + 0x10（三个 float）

已实测地址（pid 21083 下）：
    self 0x7da77a8b1e40   位置 [ 0.398, -2.684, 1.898]   E→W 精确回摆
    opp  0x7da779781d30   传敌后 [-3.20, -2.74,  2.06]，距 self 0.17

**地址会随进程重启失效** —— 用 `locate()` 重定位（见下），或直接用 `dist()` 的
「命中反馈」兜底。

用法：
    py pos_mem.py --check           读出双方坐标与距离
    py pos_mem.py --loop 20         连续读 20 次（0.1 s 间隔）
    py pos_mem.py --locate          进程换了之后重新定位
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
# ★ 2026-11-17 MuMu 迁移：_scan_transforms() 原来在函数体内写死 LDPlayer14 +
#   emulator-5554，在 MuMu 上 subprocess 直接 device-not-found，stdout 为空 ⇒
#   函数返回 []，与「扫到 0 个 Transform」不可区分。改走统一解析。
from adb_path import find_adb as _find_adb, find_serial as _find_serial  # noqa: E402

# 模块级暴露（与 devguard / cd_live / relaunch 同名同义），供调用方与自检读。
# 注意：本文件用 `import nrt_state as S`（不是 star-import），所以这里的
# ADB / SERIAL 不会被 nrt_state 的同名属性覆盖；之前那个
# `ADB=None / SER=<module 'nrt_state'>` 的读数不是本文件产生的。
ADB = _find_adb()
SERIAL = _find_serial()

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

# pid 21083 实测（Transform 基址，pos 在 +0x10）
SELF_T = 0x7da77a8b1e40
OPP_T = 0x7da779781d30
POS_OFF = 0x10


def _addr(v):
    if isinstance(v, str):
        return int(v, 16)
    return int(v)


# 缩放/四元数噪声的典型网格值。真角色坐标是任意小数，
# 至少有两个分量落在这张网格之外。
GRID = {0.0, 0.25, 0.5, 0.7, 0.71, 1.0}


def _irregular(p):
    """返回 p 里「不在网格上」的分量个数（0~3）。"""
    return sum(1 for v in p if round(abs(v), 2) not in GRID)


def _reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用（先跑 py arena.py）")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def load():
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d.get("pid"), _addr(d["self_t"]), _addr(d["opp_t"])
    except Exception:
        return None, SELF_T, OPP_T


def save(pid, st, ot):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "self_t": "0x%x" % st, "opp_t": "0x%x" % ot},
                  f, ensure_ascii=False, indent=1)


def pos_of(rd, t):
    """读一个 Transform 的 position (x,y,z)。"""
    raw, _bad = rd.read_block(t, 0x28)
    f = struct.unpack("<10f", raw[:40])
    return (f[4], f[5], f[6])


def read(rd=None):
    """-> {"self":[x,y,z], "opp":[x,y,z], "dist": 水平距离, "pid": N}"""
    if rd is None:
        rd, pid = _reader()
    else:
        pid = S._pid_int()
    cpid, st, ot = load()
    me = pos_of(rd, st)
    op = pos_of(rd, ot)
    dx = me[0] - op[0]
    dz = me[2] - op[2]
    return {"pid": pid, "self": list(me), "opp": list(op),
            "dist": (dx * dx + dz * dz) ** 0.5,
            "dist_x": abs(dx), "dist_z": abs(dz),
            "gap_y": abs(me[1] - op[1])}


def dist(rd=None):
    return read(rd)["dist"]


def _scan_transforms(pid, limit=400000):
    """调 nrtunity --scan 拿全部 Transform 候选（含 pos）。"""
    import subprocess
    BIN = "/data/local/tmp/nrtunity"
    cmd = "su -c '%s --pid %d --scan --loose --arena --limit %d'" % (BIN, pid, limit)
    out = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                         capture_output=True, text=True, timeout=240).stdout
    for line in out.splitlines():
        if line.startswith('{"transforms"'):
            return json.loads(line)["transforms"]
    return []


def locate(verbose=True):
    """重定位 self / opp 的 Transform 地址。

    ## 判据（2026-11-03 重写，避开了旧版把所有候选筛掉的死条件）
    self：复位后按 E 走 0.7 s，要求
        · x 位移 ∈ (0.2, 4.0)  且方向为 +x（E 键映射 +x）
        · |Δy| < 0.6、|Δz| < 2.0（走位时高度基本不变、纵深可能轻微漂）
        · y ∈ [-3.2, -1.6]（地面高度层，排除 UI / 相机 / 特效）
      取 x 位移最大的那个；同值多副本时取地址最小者（稳定排序）。

    opp：复位 → 记 A 快照 → 「改变敌人位置」传送 → 记 B 快照，要求
        · 该地址的 pos 变化量 > 1.0（真的被传送了）
        · 传送后距 self 的水平距离 < 1.2
        · 地面高度层
      取位移最大的那个。

    ## 为什么这么严
    实测 arena 里有 10 万级 Transform 候选、其中 864 个落在地面高度层、
    十几个和我方坐标完全重合（渲染副本）。只有「按 E 走」和「传敌」这两个
    主动事件能唯一区分它们 —— 静态比对永远挑不出来。
    """
    import relaunch as R
    import panel as P
    from nrtnet import ActClient

    rd, pid = _reader()
    act = ActClient()
    GROUND = (-3.2, -2.2)       # 实测角色脚下 y≈-2.68；-1.43 那层是相机/UI 跟随体

    def snap():
        return {t["addr"]: t["pos"] for t in _scan_transforms(pid)}

    def move(idx, s=0.85):
        # ⚠ 必须 move + release：act1 N 只是瞬时点一下，人物不动（实测帧差 9≈噪声）。
        act.send("move %d" % idx)
        time.sleep(s)
        act.send("release")
        time.sleep(0.55)

    def self_candidates(A, B):
        """A→B 之间真的走了、且坐标不像缩放/四元数噪声的 Transform。"""
        out = []
        for a in set(A) & set(B):
            p0, p1 = A[a], B[a]
            dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            if abs(dx) < 1.2 or abs(dx) > 5.0:
                continue
            if abs(dy) > 1.5 or abs(dz) > 3.0:
                continue
            if max(abs(v) for v in p0) > 30 or max(abs(v) for v in p1) > 30:
                continue
            if _irregular(p0) < 2 or _irregular(p1) < 2:
                continue
            out.append((abs(dx), a, p0, p1, dx))
        out.sort(key=lambda x: (-x[0], str(x[1])))
        return out

    # ---------------- self ----------------
    # ⚠ 贴墙时朝墙走会被夹住（实测 x=7.74 已接近边界 8.72），所以两个方向都试。
    R.tap(*P.HUD_RESET)
    time.sleep(2.0)
    A = snap()
    move(2)                     # E
    B = snap()
    cand = self_candidates(A, B)
    if verbose:
        print("[locate] pass1 A=%d B=%d self 候选 %d 个" % (len(A), len(B), len(cand)))
    if not cand:
        move(6)                 # 回到 A 附近，再往 W 走
        C = snap()
        cand = self_candidates(B, C)
        if verbose:
            print("[locate] pass2（改走 W）self 候选 %d 个" % len(cand))
    if not cand:
        raise SystemExit("没找到 self Transform（先复位并确保能动）")
    for dx, a, p0, p1, sdx in cand[:6]:
        if verbose:
            print("   %s  %s -> %s  dx=%+.2f"
                  % (a, [round(v, 2) for v in p0], [round(v, 2) for v in p1], sdx))
    self_t = _addr(cand[0][1])
    me = cand[0][3]

    # ---------------- opp ----------------
    R.tap(*P.HUD_RESET)
    time.sleep(2.0)
    C = snap()
    mp = pos_of(rd, self_t)
    P.summon_enemy()
    time.sleep(1.9)
    D = snap()

    oc = []
    for a in set(C) & set(D):
        if a == cand[0][1]:
            continue
        p0, p1 = C[a], D[a]
        mv = ((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2 + (p1[2] - p0[2]) ** 2) ** 0.5
        near = ((p1[0] - mp[0]) ** 2 + (p1[2] - mp[2]) ** 2) ** 0.5
        if mv < 1.0 or near > 1.2:
            continue
        if max(abs(v) for v in p1) > 30:
            continue
        if _irregular(p1) < 2:
            continue
        oc.append((mv, a, p0, p1, near))
    oc.sort(key=lambda x: (-x[0], str(x[1])))
    if verbose:
        print("[locate] opp 候选 %d 个" % len(oc))
        for mv, a, p0, p1, n in oc[:6]:
            print("   %s  %s -> %s  moved=%.2f near=%.2f"
                  % (a, [round(v, 2) for v in p0], [round(v, 2) for v in p1], mv, n))
    if not oc:
        raise SystemExit("没找到 opp Transform")
    opp_t = _addr(oc[0][1])

    save(pid, self_t, opp_t)
    print("[locate] 已保存  self_t=%#x  opp_t=%#x  -> %s" % (self_t, opp_t, CACHE))
    return self_t, opp_t


def locate_battle(verbose=True):
    """实战里重定位 self / opp（**不复位、不召唤**）。

    实战没有「复位」和「改变敌人位置」，所以：
      self：走 E → 走 W（两个方向都试，避免贴墙被夹住），
            取「地面层 + 只有 x 显著变化 + 两段方向相反」的 Transform。
            若只拿到单段候选（另一段贴墙不动），退化为「单段 x 位移最大者」。
      opp ：self 定位后，在**同一个 snap 里**取地面层其余 Transform，
            按「到 self 的水平距离」分组，最近的**非自身副本**簇即为对手。
            自身副本判据：与 self 位置距离 < 0.05（渲染副本会完全重合）。
    """
    from nrtnet import ActClient

    rd, pid = _reader()
    act = ActClient()
    GROUND = (-3.2, -2.2)

    def snap():
        return {t["addr"]: t["pos"] for t in _scan_transforms(pid)}

    def move(idx, s=0.85):
        # ⚠ 必须用 "move N" + "release"，不能只用 "act1 N"：
        #   act1 的摇杆是「瞬时点」，实测帧差只有 9（≈ 原地抖动），人物根本不动；
        #   move N 是按住直到 release，帧差 32，真的会走。
        act.send("move %d" % idx)
        time.sleep(s)
        act.send("release")
        time.sleep(0.55)

    A = snap()
    move(2)                     # E
    B = snap()
    move(6)                     # W 退回
    C = snap()

    def cands(P0, P1):
        """A→B 之间真的走了的 Transform（**不按固定 y 地面层筛**）。

        实战场地和训练场的地面高度不同（实测实战 y≈-0.45~-0.9，训练场 -2.68），
        所以不能用绝对 y 带。改成：
          · |dx| ∈ (0.3, 5.0)、|dy| < 1.5、|dz| < 3.0
          · 坐标量级合理（|分量| < 30）
          · 排除缩放/旋转噪声：p0 与 p1 的分量都落在 {0,0.25,0.5,0.7,1.0} 网格里
        """
        # ⚠ 只保留真正的「缩放/四元数网格」值。曾把 0.45/0.42/0.08/0.97 也塞进来，
        #   结果把真实角色的 y=-0.45 误判成网格值 → 候选被清空。
        GRID = {0.0, 0.25, 0.5, 0.7, 0.71, 1.0}

        def irregular(p):
            """返回「非网格分量」个数。缩放/四元数噪声往往 2~3 个分量正好是 0/0.25/1。"""
            n = 0
            for v in p:
                if round(abs(v), 2) not in GRID:
                    n += 1
            return n

        out = []
        for a in set(P0) & set(P1):
            p0, p1 = P0[a], P1[a]
            dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            if abs(dx) < 1.2 or abs(dx) > 5.0:      # 按住摇杆 0.85s 至少走 1.2 身位
                continue
            if abs(dy) > 1.5 or abs(dz) > 3.0:
                continue
            if max(abs(v) for v in p0) > 30 or max(abs(v) for v in p1) > 30:
                continue
            # 真角色坐标是「任意小数」，两帧都至少要有 2 个非网格分量
            if irregular(p0) < 2 or irregular(p1) < 2:
                continue
            out.append((abs(dx), a, dx))
        out.sort(key=lambda x: (-x[0], str(x[1])))
        return out

    c1 = cands(A, B)
    c2 = cands(B, C)
    if verbose:
        print("[battle-locate] A=%d B=%d C=%d  c1=%d c2=%d"
              % (len(A), len(B), len(C), len(c1), len(c2)))

    # 双向都出现、且方向相反的地址最可信
    s1 = {a: sdx for _, a, sdx in c1}
    s2 = {a: sdx for _, a, sdx in c2}
    both = [a for a in s1 if a in s2 and s1[a] * s2[a] < 0]
    if both:
        both.sort(key=lambda a: -(abs(s1[a]) + abs(s2[a])))
        self_addr = both[0]
        mode = "双向回摆"
    elif c1:
        self_addr = c1[0][1]
        mode = "单段(E)"
    elif c2:
        self_addr = c2[0][1]
        mode = "单段(W)"
    else:
        raise SystemExit("实战里没找到 self Transform（确认能走动）")

    me = B.get(self_addr) or C.get(self_addr) or A.get(self_addr)
    if verbose:
        print("[battle-locate] self  %s  模式=%s  pos=%s"
              % (hex(self_addr) if isinstance(self_addr, int) else self_addr,
                 mode, [round(v, 2) for v in me]))

    # ---- 复核 self：再走一小段，位置必须继续变 ----
    p_before = pos_of(rd, self_t)
    move(4, s=0.6)                       # S
    p_after = pos_of(rd, self_t)
    dd = abs(p_after[0] - p_before[0]) + abs(p_after[2] - p_before[2])
    if verbose:
        print("[battle-locate] 复核 self  走S: %s -> %s  Δ=%.2f"
              % ([round(v, 2) for v in p_before], [round(v, 2) for v in p_after], dd))
    if dd < 0.15:
        raise SystemExit("self 复核失败：走位后位置没变，说明选错了地址")
    me = p_after

    # ---- opp：离 self 最近、且自身不像缩放噪声的 Transform ----
    best = None
    for a, p in C.items():
        if a == self_addr:
            continue
        if max(abs(v) for v in p) > 30:
            continue
        if irregular(p) < 2:
            continue
        d = ((p[0] - me[0]) ** 2 + (p[2] - me[2]) ** 2) ** 0.5
        if d < 0.10:            # 自身渲染副本
            continue
        if d > 6.0 or abs(p[1] - me[1]) > 2.5:
            continue
        if best is None or d < best[0]:
            best = (d, a, p)
    if best is None:
        raise SystemExit("实战里没找到 opp Transform")
    if verbose:
        print("[battle-locate] opp   %s  pos=%s  dist=%.2f"
              % (hex(best[1]) if isinstance(best[1], int) else best[1],
                 [round(v, 2) for v in best[2]], best[0]))

    self_t = _addr(self_addr)
    opp_t = _addr(best[1])
    save(pid, self_t, opp_t)
    print("[battle-locate] 已保存  self_t=%#x  opp_t=%#x  -> %s"
          % (self_t, opp_t, CACHE))
    return self_t, opp_t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--locate", action="store_true")
    ap.add_argument("--battle", action="store_true")
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--hz", type=float, default=20.0)
    args = ap.parse_args()

    if args.battle:
        locate_battle()
        return
    if args.locate:
        locate()
        return

    rd, pid = _reader()
    cpid, st, ot = load()
    if cpid != pid:
        print("!! 缓存 pid %s 与当前 %s 不符，先跑 py pos_mem.py --locate" % (cpid, pid))

    n = args.loop or 1
    for i in range(n):
        r = read(rd)
        print("self %s  opp %s  dist=%.3f (x %.3f / z %.3f)"
              % ([round(v, 3) for v in r["self"]], [round(v, 3) for v in r["opp"]],
                 r["dist"], r["dist_x"], r["dist_z"]))
        if n > 1:
            time.sleep(1.0 / args.hz)


if __name__ == "__main__":
    main()
